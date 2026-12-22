"""المرحلة 5: الترحيل 19 (ربط الحساب بفرد/فرع + رمز التوزيعة + سجل أحداث التوزيع للإضافة فقط). sqlite3 فقط.
التشغيل:  python -m unittest tests.test_phase5_migration -v"""
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402

EVENT = ("INSERT INTO distribution_events (token, kind, record_id, target_type, target_id, event, user_id, username, at) "
         "VALUES (?, 'correspondence', 1, 'person', 1, ?, ?, 'u', '2026-06-01 10:00:00')")


class TestMigration19(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig19_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(18, self.tmp)
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO users (username, full_name, password_hash, role, is_active, created_at, notif_read_id) "
                     "VALUES ('admin', 'المدير', 'x', 'admin', 1, '2026-01-01 00:00:00', 0)")
        add = ("INSERT INTO record_targets (kind, record_id, target_type, target_id, electronic, electronic_at, electronic_by) "
               "VALUES ('correspondence', ?, ?, 1, ?, ?, ?)")
        conn.execute(add, (1, "branch", 0, None, ""))
        conn.execute(add, (1, "person", 1, "2026-05-01 09:00:00", "admin"))
        conn.execute(add, (2, "position", 1, "2026-05-02 09:00:00", "admin"))
        conn.commit(); conn.close()

    def test_existing_rows_unchanged_and_electronic_targets_get_tokens(self):
        backup = migrations.run(self.db, self.tmp / "b")
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertGreaterEqual(migrations.LATEST, 19)
        self.assertEqual(conn.execute("SELECT username, role, person_id, branch_id FROM users").fetchone(), ("admin", "admin", None, None))
        rows = conn.execute("SELECT target_type, electronic, dist_token FROM record_targets ORDER BY id").fetchall()
        self.assertEqual(rows[0], ("branch", 0, ""))                                  # الورقي بلا رمز
        tokens = [r[2] for r in rows[1:]]
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{32}", t) for t in tokens))
        self.assertEqual(len(set(tokens)), 2)                                         # رمز فريد لكل هدف إلكتروني
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 18)
        self.assertIsNone(old.execute("SELECT name FROM sqlite_master WHERE name = 'distribution_events'").fetchone())
        old.close()

    def test_event_log_rules_open_once_per_user_confirm_once_per_token(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute(EVENT, ("T1", "opened", 1))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(EVENT, ("T1", "opened", 1))                                  # نفس الحساب لا يفتح مرتين (يُسجَّل أول فتح)
        conn.execute(EVENT, ("T1", "opened", 2))                                      # حساب آخر مسموح
        conn.execute(EVENT, ("T1", "confirmed", 1))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(EVENT, ("T1", "confirmed", 2))                               # تأكيد واحد لكل توزيعة
        conn.execute(EVENT, ("T2", "confirmed", 1))                                   # توزيعة أخرى مستقلة
        conn.commit()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM distribution_events").fetchone()[0], 4)
        conn.close()

    def test_event_cannot_be_modified(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute(EVENT, ("T1", "confirmed", 1))
        conn.commit()
        for sql in ("UPDATE distribution_events SET username = 'غير'", "UPDATE distribution_events SET at = '2020-01-01 00:00:00'",
                    "UPDATE distribution_events SET event = 'opened'"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError) as cm:
                conn.execute(sql)
            self.assertIn("للإضافة فقط", str(cm.exception))
        self.assertEqual(conn.execute("SELECT username, event FROM distribution_events").fetchone(), ("u", "confirmed"))
        conn.close()

    def test_rerun_is_safe(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        before = sqlite3.connect(self.db).execute("SELECT dist_token FROM record_targets ORDER BY id").fetchall()
        self.assertIsNone(migrations.run(self.db, self.tmp / "b"))
        after = sqlite3.connect(self.db).execute("SELECT dist_token FROM record_targets ORDER BY id").fetchall()
        self.assertEqual(before, after)                                              # الرموز لا تتغير عند إعادة التشغيل


if __name__ == "__main__":
    unittest.main()
