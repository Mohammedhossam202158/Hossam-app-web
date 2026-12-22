"""المرحلة 2: الترحيل 17 (رتبة/اختصاص للأشخاص + جدول voyage_members). sqlite3 فقط: لا يحتاج SQLAlchemy ولا PySide6.
التشغيل:  python -m unittest tests.test_phase2_migration -v   (أو ضمن:  python -m unittest discover -s tests -v)"""
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations  # noqa: E402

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


class TestMigration17(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig17_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(16, self.tmp)
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO persons (name, is_active) VALUES ('فرد قديم', 1)")
        conn.execute("INSERT INTO voyage_categories (name, is_active, created_at) VALUES ('تدريب', 1, '2026-01-01 00:00:00')")
        conn.execute("INSERT INTO voyages (name, category_id, start_at, end_at, sea_hours, nautical_miles, crew_list_link, created_at) "
                     "VALUES ('طلعة', 1, '2026-06-01 08:00:00', '2026-06-01 16:00:00', NULL, 0, '\\\\srv\\share\\crew.pdf', '2026-01-01 00:00:00')")
        conn.commit(); conn.close()

    def test_v16_to_17_adds_columns_and_table_without_touching_data(self):
        backup = migrations.run(self.db, self.tmp / "b")
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertGreaterEqual(migrations.LATEST, 17)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(persons)")}
        self.assertTrue({"rank", "specialty"} <= cols)
        self.assertEqual(conn.execute("SELECT name, rank, specialty FROM persons").fetchone(), ("فرد قديم", "", ""))
        self.assertEqual(conn.execute("SELECT sea_hours, nautical_miles, crew_list_link FROM voyages").fetchone(),
                         (None, 0.0, "\\\\srv\\share\\crew.pdf"))            # NULL يبقى NULL، والصفر صفر، وكشف الطاقم كما هو
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM voyage_members").fetchone()[0], 0)
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))                  # النسخة الاحتياطية قبل الترحيل: إصدار 16 بلا الجدول
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 16)
        self.assertIsNone(old.execute("SELECT name FROM sqlite_master WHERE name = 'voyage_members'").fetchone())
        old.close()

    def test_unique_member_per_voyage_and_many_to_many(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO persons (name, is_active) VALUES ('فرد ثانٍ', 1)")
        add = "INSERT INTO voyage_members (voyage_id, person_id, added_at) VALUES (?, ?, '2026-06-01 00:00:00')"
        conn.execute(add, (1, 1))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(add, (1, 1))                                           # لا تكرار داخل الطلعة
        conn.execute(add, (1, 2))                                               # فردان في طلعة
        conn.execute("INSERT INTO voyages (name, category_id, start_at, end_at, created_at) "
                     "VALUES ('طلعة 2', 1, '2026-07-01 08:00:00', '2026-07-01 16:00:00', '2026-01-01 00:00:00')")
        conn.execute(add, (2, 1))                                               # الفرد نفسه في طلعة أخرى
        conn.commit()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM voyage_members").fetchone()[0], 3)
        conn.close()

    def test_rerun_is_safe(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        self.assertIsNone(migrations.run(self.db, self.tmp / "b"))              # لا يتكرر ولا يفسد شيئًا
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0], 1)
        conn.close()


if __name__ == "__main__":
    unittest.main()
