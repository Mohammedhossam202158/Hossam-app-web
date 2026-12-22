"""المرحلة 2 (الخطة الجديدة): الترحيل 21 (حذف دور «مستلم توزيعات»). sqlite3 فقط.
التشغيل:  python -m unittest tests.test_p2_migration -v"""
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestMigration21(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig21_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(20, self.tmp)
        conn = sqlite3.connect(self.db)
        add = ("INSERT INTO users (username, full_name, password_hash, role, is_active, created_at, notif_read_id, person_id, branch_id) "
               "VALUES (?, ?, 'x', ?, 1, '2026-01-01 00:00:00', 0, ?, ?)")
        conn.execute(add, ("admin", "المدير", "admin", None, None))
        conn.execute(add, ("ed", "محرر", "editor", 3, None))
        conn.execute(add, ("rec_p", "مستلم فرد", "recipient", 7, None))
        conn.execute(add, ("rec_b", "مستلم فرع", "recipient", None, 2))
        conn.commit(); conn.close()

    def test_recipient_accounts_become_inactive_viewers_others_untouched(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        conn = sqlite3.connect(self.db)
        rows = {r[0]: r[1:] for r in conn.execute("SELECT username, role, is_active, person_id, branch_id FROM users")}
        self.assertEqual(rows["admin"], ("admin", 1, None, None))
        self.assertEqual(rows["ed"], ("editor", 1, 3, None))                                  # غير المستلمين كما هم
        self.assertEqual(rows["rec_p"], ("viewer", 0, 7, None))                               # مشاهد معطّل: لا اتساع في الصلاحيات بلا قرار المدير
        self.assertEqual(rows["rec_b"], ("viewer", 0, None, 2))                               # والربط محفوظ
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE role = 'recipient'").fetchone()[0], 0)
        conn.close()

    def test_rerun_is_safe_and_does_not_disable_reenabled_accounts(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE users SET is_active = 1 WHERE username = 'rec_p'")                # المدير راجعه وفعّله
        conn.commit(); conn.close()
        self.assertIsNone(migrations.run(self.db, self.tmp / "b"))
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT role, is_active FROM users WHERE username = 'rec_p'").fetchone(), ("viewer", 1))
        conn.close()


if __name__ == "__main__":
    unittest.main()
