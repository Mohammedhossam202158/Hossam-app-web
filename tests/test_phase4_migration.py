"""المرحلة 4: الترحيل 18 (علامة التوزيع الإلكتروني في record_targets + الأعمال الإضافية + تعيين المصرّح لهم بتاريخ).
sqlite3 فقط: لا يحتاج SQLAlchemy ولا PySide6.   التشغيل:  python -m unittest tests.test_phase4_migration -v"""
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestMigration18(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig18_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(17, self.tmp)
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO persons (name, is_active) VALUES ('فرد', 1)")
        conn.execute("INSERT INTO record_targets (kind, record_id, target_type, target_id) VALUES ('correspondence', 1, 'branch', 1)")
        conn.execute("INSERT INTO record_targets (kind, record_id, target_type, target_id) VALUES ('signal', 2, 'person', 1)")
        conn.commit(); conn.close()

    def test_existing_distribution_rows_stay_paper_and_unchanged(self):
        backup = migrations.run(self.db, self.tmp / "b")
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertGreaterEqual(migrations.LATEST, 18)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(record_targets)")}
        self.assertTrue({"electronic", "electronic_at", "electronic_by"} <= cols)
        rows = conn.execute("SELECT kind, record_id, target_type, target_id, electronic, electronic_at, electronic_by "
                            "FROM record_targets ORDER BY id").fetchall()
        self.assertEqual(rows, [("correspondence", 1, "branch", 1, 0, None, ""), ("signal", 2, "person", 1, 0, None, "")])
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 17)
        self.assertIsNone(old.execute("SELECT name FROM sqlite_master WHERE name = 'positions'").fetchone())
        old.close()

    def test_positions_and_holders_tables(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO positions (name, is_active, created_at) VALUES ('وظيفة', 1, '2026-01-01 00:00:00')")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO positions (name, is_active, created_at) VALUES ('وظيفة', 1, '2026-01-02 00:00:00')")   # الاسم فريد
        conn.close()

    def test_one_open_holder_per_person_but_history_allowed(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO positions (name, is_active, created_at) VALUES ('وظيفة', 1, '2026-01-01 00:00:00')")
        add = "INSERT INTO position_persons (position_id, person_id, valid_from, valid_to) VALUES (1, 1, ?, ?)"
        conn.execute(add, ("2026-01-01 00:00:00", None))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(add, ("2026-02-01 00:00:00", None))                                  # تعيين مفتوح ثانٍ لنفس الفرد: مرفوض
        conn.execute("UPDATE position_persons SET valid_to = '2026-03-01 00:00:00' WHERE valid_to IS NULL")   # إنهاء التعيين
        conn.execute(add, ("2026-04-01 00:00:00", None))                                      # إعادة التعيين لاحقًا: يُسمح (التاريخ يبقى)
        conn.execute(add, ("2025-01-01 00:00:00", "2025-06-01 00:00:00"))                     # تعيينات مغلقة قديمة متعددة مسموحة
        conn.commit()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM position_persons").fetchone()[0], 3)
        conn.close()

    def test_rerun_is_safe(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        self.assertIsNone(migrations.run(self.db, self.tmp / "b"))
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM record_targets").fetchone()[0], 2)
        conn.close()


if __name__ == "__main__":
    unittest.main()
