"""المرحلة 1 (الخطة الجديدة): الترحيل 20 (سجل تعديلات التوزيعة للإضافة فقط). sqlite3 فقط: بلا SQLAlchemy ولا PySide6.
التشغيل:  python -m unittest tests.test_p1_migration -v"""
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestMigration20(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig20_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(19, self.tmp)
        conn = sqlite3.connect(self.db)
        add = ("INSERT INTO record_targets (kind, record_id, target_type, target_id, electronic, electronic_at, electronic_by, dist_token) "
               "VALUES (?, ?, ?, 1, ?, ?, ?, ?)")
        conn.execute(add, ("correspondence", 1, "branch", 0, None, "", ""))                          # ورقي قديم
        conn.execute(add, ("correspondence", 1, "person", 1, "2026-05-01 09:00:00", "admin", "a" * 32))
        conn.execute(add, ("signal", 2, "position", 1, "2026-05-02 10:30:00", "editor", "b" * 32))
        conn.commit(); conn.close()

    def test_log_table_backfilled_only_for_electronic_targets_and_old_rows_untouched(self):
        backup = migrations.run(self.db, self.tmp / "b")
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertGreaterEqual(migrations.LATEST, 20)
        log = conn.execute("SELECT kind, record_id, target_type, target_id, token, action, electronic, at, by_user "
                           "FROM record_target_log ORDER BY id").fetchall()
        self.assertEqual(log, [("correspondence", 1, "person", 1, "a" * 32, "added", 1, "2026-05-01 09:00:00", "admin"),
                               ("signal", 2, "position", 1, "b" * 32, "added", 1, "2026-05-02 10:30:00", "editor")])   # الورقي بلا سجل
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM record_targets").fetchone()[0], 3)
        self.assertEqual(conn.execute("SELECT dist_token FROM record_targets ORDER BY id").fetchall(), [("",), ("a" * 32,), ("b" * 32,)])
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 19)
        self.assertIsNone(old.execute("SELECT name FROM sqlite_master WHERE name = 'record_target_log'").fetchone())
        old.close()

    def test_log_is_append_only_for_updates(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO record_target_log (kind, record_id, target_type, target_id, token, action, electronic, at, by_user) "
                     "VALUES ('correspondence', 1, 'branch', 1, '', 'removed', 0, '2026-06-01 08:00:00', 'admin')")
        conn.commit()
        for sql in ("UPDATE record_target_log SET by_user = 'مزوَّر'", "UPDATE record_target_log SET at = '2020-01-01 00:00:00'",
                    "UPDATE record_target_log SET action = 'added'"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError) as cm:
                conn.execute(sql)
            self.assertIn("للإضافة فقط", str(cm.exception))
        conn.close()

    def test_rerun_is_safe(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        self.assertIsNone(migrations.run(self.db, self.tmp / "b"))
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM record_target_log").fetchone()[0], 2)    # لا تكرار للسجلات المنقولة
        conn.close()


if __name__ == "__main__":
    unittest.main()
