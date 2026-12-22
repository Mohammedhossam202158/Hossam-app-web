"""المراجعة النهائية: (1) ترحيل كامل من الإصدار 1 إلى الأحدث بحفظ كل البيانات القديمة، (2) مطابقة أعمدة نماذج database.py
لأعمدة القاعدة المُرحَّلة (غيابها يعني فشل استعلامات SQLAlchemy على القواعد القديمة)، (3) سلامة القاعدة. sqlite3 وast فقط.
التشغيل:  python -m unittest tests.test_final_schema -v"""
import ast
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import LEGACY_SQL  # noqa: E402


def model_columns() -> dict[str, set[str]]:
    """أعمدة كل جدول كما تعرّفها النماذج (أسماء mapped_column) بقراءة database.py دون استيراده."""
    tree = ast.parse((ROOT / "app" / "database.py").read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        table = next((s.value.value for s in cls.body if isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in s.targets)
                      and isinstance(s.value, ast.Constant)), None)
        if table:
            out[table] = {s.target.id for s in cls.body if isinstance(s, ast.AnnAssign) and isinstance(s.value, ast.Call)
                          and getattr(s.value.func, "id", "") == "mapped_column"}
    return out


class TestFullChain(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="final_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = self.tmp / "old.db"
        conn = sqlite3.connect(self.db)
        conn.executescript(LEGACY_SQL)
        conn.execute("INSERT INTO correspondence (type, number, date, title, status, is_deleted) VALUES ('وارد', '7', '2025-03-01', 'كتاب قديم', 'جديدة', 0)")
        conn.execute("INSERT INTO correspondence (type, number, date, title, status, is_deleted) VALUES ('صادر', '8', '2025-03-02', 'رد قديم', 'جديدة', 1)")
        conn.execute("INSERT INTO attachments (correspondence_id, file_name, file_path) VALUES (1, 'ملف', '2025/a.pdf')")
        conn.execute("INSERT INTO options (kind, value) VALUES ('department', 'قسم قديم')")
        conn.commit()
        conn.close()
        self.backup = migrations.run(self.db, self.tmp / "backups")

    def test_runs_to_latest_and_keeps_every_old_row(self):
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertEqual(conn.execute("SELECT number, title, is_deleted FROM correspondence ORDER BY id").fetchall(),
                         [("7", "كتاب قديم", 0), ("8", "رد قديم", 1)])                   # المحذوف ناعمًا يبقى محذوفًا ولا يعود
        self.assertEqual(conn.execute("SELECT file_name, file_path, kind, store FROM attachments").fetchone(), ("ملف", "2025/a.pdf", "file", ""))
        self.assertEqual(conn.execute("SELECT value FROM options").fetchone()[0], "قسم قديم")
        conn.close()

    def test_database_integrity_and_backup_exists_with_old_version(self):
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        conn.close()
        old = sqlite3.connect(next(Path(self.backup).glob("*.db")))
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 0)               # نسخة ما قبل الترحيل كما كانت
        self.assertEqual(old.execute("SELECT COUNT(*) FROM correspondence").fetchone()[0], 2)
        old.close()

    def test_second_run_is_noop(self):
        before = sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        self.assertIsNone(migrations.run(self.db, self.tmp / "backups"))
        self.assertEqual(sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], before)

    def test_every_model_column_exists_in_the_migrated_schema(self):
        conn = sqlite3.connect(self.db)
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = {}
        for table, cols in model_columns().items():
            if table in existing:
                have = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
                if cols - have:
                    missing[table] = sorted(cols - have)
        conn.close()
        self.assertEqual(missing, {}, "أعمدة معرّفة في النماذج وغائبة عن القاعدة المُرحَّلة")

    def test_new_phase_tables_and_columns_are_covered_by_the_check(self):
        cols = model_columns()
        for table, expected in (("persons", {"rank", "specialty"}), ("voyage_members", {"voyage_id", "person_id"}),
                                ("positions", {"name", "is_active"}), ("position_persons", {"valid_from", "valid_to"}),
                                ("record_targets", {"electronic", "electronic_at", "dist_token"}), ("users", {"person_id", "branch_id"}),
                                ("distribution_events", {"token", "event", "actor_name", "at"}), ("attachments", {"store"})):
            self.assertTrue(expected <= cols[table], table)
        conn = sqlite3.connect(self.db)
        for table in ("voyage_members", "positions", "position_persons", "distribution_events"):
            self.assertIsNotNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone(), table)
        conn.close()


class TestDistributionInvariants(unittest.TestCase):
    """فحوص ثابتة على الأكواد لثوابت أمان التوزيع الإلكتروني (لا تحتاج تشغيل البرنامج)."""

    @staticmethod
    def app_sources() -> dict[str, str]:
        return {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "app").glob("*.py")}

    @staticmethod
    def func_source(src: str, name: str) -> str:
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return ast.get_source_segment(src, node)
        raise AssertionError(name)

    def test_only_distribution_module_creates_events(self):
        for name, src in self.app_sources().items():
            if name not in ("distribution.py", "database.py"):
                self.assertNotIn("DistributionEvent(", src, f"{name} يُنشئ أحداث توزيعة خارج distribution.py")

    def test_confirmed_event_only_in_confirm_distribution_after_the_rules(self):
        src = self.app_sources()["distribution.py"]
        self.assertEqual(src.count('"confirmed")'), src.count('_event(s, user, t, "confirmed")') + src.count('e.event == "confirmed")'))
        confirm = self.func_source(src, "confirm_distribution")
        self.assertIn('_event(s, user, t, "confirmed")', confirm)
        self.assertLess(confirm.index("confirm_block_reason"), confirm.index('_event(s, user, t, "confirmed")'))
        for needle in ("opened_by_me", "user.id", "_scope(s, user)", "RecordTarget.electronic.is_(True)"):
            self.assertIn(needle, confirm)
        for other in ("note_open", "open_distribution_attachment", "my_distributions", "follow_up", "record_review", "list_events"):
            self.assertNotIn('"confirmed")', self.func_source(src, other).replace('e.event == "confirmed")', ""), other)

    def test_no_code_updates_or_deletes_events(self):
        for name, src in self.app_sources().items():
            if name == "database.py":
                continue
            for bad in ("delete(DistributionEvent", "update(DistributionEvent", "s.delete(ev", "DistributionEvent.__table__.delete"):
                self.assertNotIn(bad, src, name)

    def test_open_event_is_recorded_only_after_a_successful_open(self):
        body = self.func_source(self.app_sources()["services.py"], "_open_target")
        first, last = body.index("_note_attachment_opened(att)"), body.rindex("_note_attachment_opened(att)")
        self.assertLess(body.index("webbrowser.open(target)"), first)                # رابط: يُسجَّل بعد نجاح الفتح لا قبله
        self.assertLess(body.index("تعذّر فتح الرابط"), first)                       # وفشله يرفع خطأ قبل التسجيل
        self.assertLess(body.index("تعذّر فتح المرفق"), last)                        # ملف غير موجود: خطأ قبل التسجيل
        self.assertLess(body.index("_launch(target)"), last)                         # ملف: يُسجَّل بعد تشغيل الفتح

    def test_no_permission_mentions_the_removed_recipient_role(self):
        tree = ast.parse((ROOT / "app" / "security.py").read_text(encoding="utf-8"))
        perms = next(n for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "PERMISSIONS")
        self.assertNotIn("recipient", ast.unparse(perms.value))


if __name__ == "__main__":
    unittest.main()
