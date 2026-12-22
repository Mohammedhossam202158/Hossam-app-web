"""اختبارات الترحيل 16 (عمود store) وأداة ترحيل المرفقات القديمة app/relink_attachments.py.
لا تحتاج SQLAlchemy ولا PySide6 (sqlite3 فقط)، وتعمل على قواعد ومجلدات مؤقتة ولا تلمس بيانات حقيقية.
التشغيل:  python -m unittest tests.test_relink_attachments -v   (أو ضمن:  python -m unittest discover -s tests -v)"""
import csv
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations, paths, relink_attachments as rl  # noqa: E402
from app.security import AppError  # noqa: E402

LEGACY_SQL = """
    CREATE TABLE correspondence (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(10), number VARCHAR(50),
      code VARCHAR(50) DEFAULT '', date DATE, title VARCHAR(300), subject TEXT DEFAULT '', department VARCHAR(120) DEFAULT '',
      party VARCHAR(200) DEFAULT '', status VARCHAR(30) DEFAULT 'جديدة', importance VARCHAR(30) DEFAULT 'عادية',
      confidentiality VARCHAR(30) DEFAULT 'عادية', employee VARCHAR(120) DEFAULT '', notes TEXT DEFAULT '',
      is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME);
    CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, correspondence_id INTEGER, file_name VARCHAR(300),
      file_path VARCHAR(500), created_at DATETIME);
    CREATE TABLE options (id INTEGER PRIMARY KEY AUTOINCREMENT, kind VARCHAR(20), value VARCHAR(200));
"""


def legacy_db_at(version: int, folder: Path) -> Path:
    """قاعدة مبنية بخطوات الترحيل حتى الإصدار المطلوب (كما في test_phase5)."""
    d = folder / f"v{version}.db"
    conn = sqlite3.connect(d, isolation_level=None)
    conn.executescript(LEGACY_SQL)
    conn.execute("BEGIN")
    for step in range(1, version + 1):
        for st in migrations.STEPS.get(step, []):
            conn.execute(st)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.execute("COMMIT")
    conn.close()
    return d


def add_att(conn, table, rec_id, name, path, kind="link", store=None):
    fk = "correspondence_id" if table == "attachments" else "signal_id"
    cols, vals = [fk, "file_name", "file_path", "kind", "description", "created_at"], [rec_id, name, path, kind, "", "2025-01-01 10:00:00"]
    if store is not None:
        cols.append("store"); vals.append(store)
    conn.execute(f'INSERT INTO "{table}" ({", ".join(cols)}) VALUES ({", ".join("?" * len(vals))})', vals)


def dump(db: Path):
    conn = sqlite3.connect(db)
    try:
        return {t: conn.execute(f'SELECT * FROM "{t}" ORDER BY id').fetchall() for t in ("attachments", "signal_attachments")}
    finally:
        conn.close()


class TestMigration16(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="relink_mig_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_v15_to_v16_adds_store_and_keeps_data(self):
        d = legacy_db_at(15, self.tmp)
        conn = sqlite3.connect(d)
        add_att(conn, "attachments", 1, "ملف", "\\\\old\\share\\a.pdf")
        add_att(conn, "attachments", 1, "قديم", "2025/legacy.pdf", kind="file")
        add_att(conn, "signal_attachments", 2, "إشارة", "https://server/s.pdf")
        conn.commit()
        before = dump(d)
        conn.close()
        backup = migrations.run(d, self.tmp / "backups")
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertGreaterEqual(migrations.LATEST, 16)                               # الترحيل 16 (store) ضمن السلسلة
        for table in ("attachments", "signal_attachments"):
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            self.assertIn("store", cols)
            old_rows = before[table]
            new_rows = conn.execute(f'SELECT * FROM "{table}" ORDER BY id').fetchall()
            self.assertEqual([r[:-1] for r in new_rows], old_rows, table)            # الأعمدة القديمة كما هي
            self.assertTrue(all(r[-1] == "" for r in new_rows))                     # store فارغ لكل القيم الحالية
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))                       # النسخة الاحتياطية: الإصدار 15 بلا العمود
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 15)
        self.assertNotIn("store", [r[1] for r in old.execute('PRAGMA table_info("attachments")')])
        old.close()

    def test_migration_is_safe_to_rerun(self):
        d = legacy_db_at(15, self.tmp)
        self.assertIsNotNone(migrations.run(d, self.tmp / "b"))
        before = dump(d)
        self.assertIsNone(migrations.run(d, self.tmp / "b"))                         # لا شيء يتكرر
        self.assertEqual(dump(d), before)
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        conn.close()

    def test_old_v1_database_reaches_16_with_store_column(self):
        d = self.tmp / "old.db"
        conn = sqlite3.connect(d)
        conn.executescript(LEGACY_SQL)
        conn.execute("INSERT INTO attachments (correspondence_id,file_name,file_path) VALUES (7,'ملف','2025/a.pdf')")
        conn.commit(); conn.close()
        self.assertIsNotNone(migrations.run(d, self.tmp / "b"))
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("SELECT file_path, kind, store FROM attachments").fetchone(), ("2025/a.pdf", "file", ""))
        conn.close()


class TestRelinkTool(unittest.TestCase):
    LEGACY_LETTERS = "\\\\old\\share\\مكاتبات قديمة"
    LEGACY_SIGNALS = "Q:\\إشارات قديمة"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="relink_tool_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        dist = self.tmp / "توزيع جديد بمسافات"
        self.letters, self.signals = dist / "مرفقات المكاتبات", dist / "مرفقات الإشارات"
        (dist / "البرنامج").mkdir(parents=True)
        for p in (self.letters / "2025", self.signals):
            p.mkdir(parents=True)
        self.cfg_file = dist / "البرنامج" / paths.CONFIG_NAME
        self.cfg_file.write_text(json.dumps({
            "distribution_root": "..", "correspondence_attachments": "مرفقات المكاتبات", "signal_attachments": "مرفقات الإشارات",
            "legacy_roots": {"correspondence": [self.LEGACY_LETTERS], "signals": [self.LEGACY_SIGNALS]}}, ensure_ascii=False), encoding="utf-8")
        self.cfg = paths.load_config(self.cfg_file)
        self.files = {"a": self.letters / "2025" / "كتاب 1.pdf", "cur": self.letters / "2025" / "حالي.pdf", "s": self.signals / "إشارة 9.pdf"}
        for f in self.files.values():
            f.write_bytes(b"%PDF-" + f.name.encode("utf-8"))
        self.snapshot = {f: f.read_bytes() for f in self.files.values()}
        self.db = legacy_db_at(15, self.tmp)
        migrations.run(self.db, self.tmp / "mig")
        conn = sqlite3.connect(self.db)
        add_att(conn, "attachments", 1, "1", self.LEGACY_LETTERS + "\\2025\\كتاب 1.pdf")                 # يُرحَّل (جذر قديم + موجود)
        add_att(conn, "attachments", 1, "2", self.LEGACY_LETTERS + "\\2025\\غير موجود.pdf")             # لا يُرحَّل (غير موجود)
        add_att(conn, "attachments", 2, "3", "https://server/x.pdf")                                  # خارجي
        add_att(conn, "attachments", 2, "4", str(self.files["cur"]))                                  # يُرحَّل (داخل المجلد الحالي)
        add_att(conn, "attachments", 3, "5", "Z:\\مكان آخر\\كتاب 1.pdf")                              # بنفس اسم ملف موجود: لا يُرحَّل بالاسم
        add_att(conn, "attachments", 3, "6", "2025/legacy.pdf", kind="file")                          # قديم منسوخ: لا يُمَس
        add_att(conn, "attachments", 3, "7", self.LEGACY_SIGNALS + "\\إشارة 9.pdf")                    # جذر الإشارات داخل جدول المكاتبات: يُرحَّل إلى signals
        add_att(conn, "signal_attachments", 4, "8", self.LEGACY_SIGNALS + "\\إشارة 9.pdf")             # يُرحَّل إلى signals
        add_att(conn, "signal_attachments", 4, "9", "\\\\old\\share\\مكاتبات قديمة\\2025\\كتاب 1.pdf")  # يُرحَّل إلى correspondence حتى من جدول الإشارات
        conn.commit(); conn.close()

    def rows(self, table="attachments"):
        conn = sqlite3.connect(self.db)
        try:
            return {r[0]: r[1:] for r in conn.execute(f'SELECT file_name, file_path, store, kind FROM "{table}"')}
        finally:
            conn.close()

    def test_dry_run_changes_nothing_and_reports(self):
        before = dump(self.db)
        report = self.tmp / "out" / "report.csv"
        res = rl.run(self.db, self.cfg, apply=False, report_path=report)
        self.assertEqual(dump(self.db), before)                              # القاعدة كما هي
        self.assertEqual((res["changed"], res["skipped"], res["backup"]), (5, 3, None))
        with open(report, encoding="utf-8-sig", newline="") as f:
            data = list(csv.DictReader(f))
        self.assertEqual(len(data), 8)
        status = {(r["الوحدة"], r["رقم المرفق"]): r["الحالة"] for r in data}
        self.assertEqual(status[("مكاتبة", "1")], "سيتم")
        self.assertEqual(status[("مكاتبة", "2")], "لم يُرحَّل")
        self.assertIn("غير موجود", [r["السبب"] for r in data if r["رقم المرفق"] == "2" and r["الوحدة"] == "مكاتبة"][0])
        self.assertTrue(all(r["المسار المخزّن"] for r in data))

    def test_apply_migrates_only_verified_rows_and_keeps_files(self):
        res = rl.run(self.db, self.cfg, apply=True, backup_dir=self.tmp / "backups")
        self.assertEqual(res["changed"], 5)
        letters = self.rows("attachments")
        self.assertEqual(letters["1"], ("2025/كتاب 1.pdf", "correspondence", "link"))
        self.assertEqual(letters["4"], ("2025/حالي.pdf", "correspondence", "link"))
        self.assertEqual(letters["2"][1:], ("", "link"))                                   # غير موجود: كما هو
        self.assertEqual(letters["2"][0], self.LEGACY_LETTERS + "\\2025\\غير موجود.pdf")
        self.assertEqual(letters["3"], ("https://server/x.pdf", "", "link"))               # الرابط الخارجي كما هو
        self.assertEqual(letters["5"], ("Z:\\مكان آخر\\كتاب 1.pdf", "", "link"))           # لا ترحيل بالاسم وحده
        self.assertEqual(letters["6"], ("2025/legacy.pdf", "", "file"))                    # المنسوخ القديم لا يُمَس
        self.assertEqual(letters["7"], ("إشارة 9.pdf", "signals", "link"))                 # المخزن بحسب المجلد الفعلي لا نوع الجدول
        signals = self.rows("signal_attachments")
        self.assertEqual(signals["8"], ("إشارة 9.pdf", "signals", "link"))
        self.assertEqual(signals["9"], ("2025/كتاب 1.pdf", "correspondence", "link"))
        for att in ("1", "4"):                                                             # المسار المحوَّل يُحلّ لنفس الملف الفعلي
            self.assertTrue(paths.resolve(self.cfg, "correspondence", letters[att][0]).is_file())
        self.assertEqual({f: f.read_bytes() for f in self.files.values()}, self.snapshot)  # لا ملف تغيّر أو حُذف

    def test_apply_takes_backup_first_and_keeps_schema_version(self):
        before = dump(self.db)
        res = rl.run(self.db, self.cfg, apply=True, backup_dir=self.tmp / "backups")
        old = sqlite3.connect(Path(res["backup"]) / "correspondence.db")
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertEqual([r[:-1] for r in old.execute("SELECT * FROM attachments ORDER BY id")], [r[:-1] for r in before["attachments"]])
        self.assertTrue(all(r[-1] == "" for r in old.execute("SELECT * FROM attachments")))   # النسخة قبل أي تغيير
        old.close()
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        conn.close()

    def test_rerun_is_idempotent(self):
        rl.run(self.db, self.cfg, apply=True, backup_dir=self.tmp / "backups")
        after_first = dump(self.db)
        res = rl.run(self.db, self.cfg, apply=True, backup_dir=self.tmp / "backups")
        self.assertEqual(res["changed"], 0)
        self.assertIsNone(res["backup"])                                                     # لا نسخة بلا تغيير
        self.assertEqual(dump(self.db), after_first)

    def test_without_declared_legacy_roots_only_current_folder_rows_migrate(self):
        cfg = paths.build_config(self.cfg.config_dir, "..", {"correspondence_attachments": "مرفقات المكاتبات",
                                                             "signal_attachments": "مرفقات الإشارات"})
        res = rl.run(self.db, cfg, apply=True, backup_dir=self.tmp / "b")
        self.assertEqual(res["changed"], 1)                                                  # صف «حالي» فقط
        self.assertEqual(self.rows()["4"][1], "correspondence")
        self.assertEqual(self.rows()["1"][1], "")

    def test_ambiguous_legacy_root_is_not_migrated(self):
        cfg = paths.build_config(self.cfg.config_dir, "..", {"correspondence_attachments": "مرفقات المكاتبات",
                                                             "signal_attachments": "مرفقات الإشارات"},
                                 {"correspondence": ["Q:\\shared"], "signals": ["Q:\\shared"]})
        conn = sqlite3.connect(self.db)
        add_att(conn, "attachments", 9, "10", "Q:\\shared\\كتاب 1.pdf")
        conn.commit(); conn.close()
        rl.run(self.db, cfg, apply=True, backup_dir=self.tmp / "b")
        self.assertEqual(self.rows()["10"], ("Q:\\shared\\كتاب 1.pdf", "", "link"))

    def test_requires_current_schema_and_backup_dir(self):
        old_db = legacy_db_at(15, self.tmp / "old")  if (self.tmp / "old").mkdir() is None else None
        with self.assertRaises(AppError):
            rl.run(old_db, self.cfg)
        with self.assertRaises(AppError):
            rl.run(self.db, self.cfg, apply=True)                                            # بلا مجلد نسخة احتياطية
        with self.assertRaises(AppError):
            rl.run(self.tmp / "missing.db", self.cfg)


if __name__ == "__main__":
    unittest.main()
