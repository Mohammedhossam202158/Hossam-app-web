"""اختبارات المرحلة العاشرة: النظام الموحّد للجداول، الفرز حسب النوع، حفظ التفضيلات لكل مستخدم، مراجعة الترتيب، وترحيل الفهارس v29."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from app import migrations, ui_table

ROOT = Path(__file__).resolve().parent.parent


class TestUnifiedTablePure(unittest.TestCase):
    def test_sort_keys_by_type(self):
        # فرز رقمي صحيح (2 قبل 10، والفارغ في الآخر)
        nums = [None, 10, 2, 1.5, "", 0]
        ordered = sorted(nums, key=ui_table.sort_key_num)
        self.assertEqual(ordered[:4], [0, 1.5, 2, 10])
        self.assertIn(ordered[4], (None, ""))

        # فرز تاريخ ووقت صحيح (الأقدم ← الأحدث، والفارغ في الآخر)
        dates = [None, date(2026, 12, 1), date(2025, 1, 5), date(2026, 2, 10)]
        self.assertEqual(sorted(dates, key=ui_table.sort_key_date),
                         [date(2025, 1, 5), date(2026, 2, 10), date(2026, 12, 1), None])

        dts = [None, datetime(2026, 5, 1, 14, 0), datetime(2026, 5, 1, 9, 30)]
        self.assertEqual(sorted(dts, key=ui_table.sort_key_date),
                         [datetime(2026, 5, 1, 9, 30), datetime(2026, 5, 1, 14, 0), None])

        # فرز نصي عربي طبيعي (2/2026 قبل 10/2026، وتوحيد الألف)
        texts = ["10/2026", "2/2026", "أحمد", "إبراهيم"]
        res = sorted(texts, key=ui_table.sort_key_text)
        self.assertLess(res.index("2/2026"), res.index("10/2026"))

    def test_visual_order_validation(self):
        self.assertEqual(ui_table.valid_visual_order(4, [2, 0, 3, 1]), [2, 0, 3, 1])
        self.assertIsNone(ui_table.valid_visual_order(4, [0, 1, 2]))          # طول مختلف
        self.assertIsNone(ui_table.valid_visual_order(4, [0, 0, 2, 3]))       # تكرار
        self.assertIsNone(ui_table.valid_visual_order(4, [0, 1, 2, 9]))       # خارج النطاق
        self.assertIsNone(ui_table.valid_visual_order(4, None))

    def test_per_user_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ui_state.json"
            ui_table.save_table_prefs(p, "u_1", "audit_log", {"widths": [150, 120], "order": [1, 0], "sort_col": 0, "sort_desc": True})
            ui_table.save_table_prefs(p, "u_2", "audit_log", {"widths": [200, 90], "order": [0, 1], "sort_col": 1, "sort_desc": False})

            p1 = ui_table.load_table_prefs(p, "u_1", "audit_log")
            p2 = ui_table.load_table_prefs(p, "u_2", "audit_log")
            self.assertEqual(p1["widths"], [150, 120])
            self.assertEqual(p1["order"], [1, 0])
            self.assertEqual(p2["widths"], [200, 90])
            self.assertEqual(p2["sort_desc"], False)
            self.assertEqual(ui_table.load_table_prefs(p, "u_99", "audit_log"), {})


class TestMigrationV29Indexes(unittest.TestCase):
    def test_v29_is_latest_and_idempotent(self):
        self.assertEqual(migrations.LATEST, 29)
        self.assertIn(29, migrations.STEPS)
        for sql in migrations.STEPS[29]:
            self.assertIn("CREATE INDEX IF NOT EXISTS", sql)

    def test_full_migration_to_v29_creates_indexes(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db = p / "test.db"
            bkp = p / "backups"
            # إنشاء هيكل v1 أساسي ثم الترحيل حتى v29
            c = sqlite3.connect(db)
            c.executescript("""
                CREATE TABLE correspondence (
                    id INTEGER PRIMARY KEY, type VARCHAR(20), number VARCHAR(60), code VARCHAR(60),
                    date DATE, title VARCHAR(300), subject TEXT, department VARCHAR(100),
                    party VARCHAR(200), status VARCHAR(30), importance VARCHAR(20),
                    confidentiality VARCHAR(20), employee VARCHAR(100), notes TEXT,
                    is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME
                );
                CREATE TABLE attachments (
                    id INTEGER PRIMARY KEY, correspondence_id INTEGER, file_name VARCHAR(255),
                    file_path VARCHAR(500), uploaded_at DATETIME
                );
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY, username VARCHAR(60) UNIQUE, full_name VARCHAR(120),
                    password_hash VARCHAR(255), role VARCHAR(20), is_active BOOLEAN DEFAULT 1,
                    created_at DATETIME, last_login DATETIME
                );
                CREATE TABLE audit_log (
                    id INTEGER PRIMARY KEY, timestamp DATETIME, user_id INTEGER, username VARCHAR(60),
                    action VARCHAR(30), entity VARCHAR(30), entity_id INTEGER, details TEXT
                );
                CREATE TABLE options (
                    id INTEGER PRIMARY KEY, kind VARCHAR(40), value VARCHAR(200)
                );
                PRAGMA user_version = 1;
            """)
            c.commit()
            c.close()

            migrations.run(db, bkp)
            c = sqlite3.connect(db)
            try:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 29)
                self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                idxs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                for expected in (
                    "ix_record_targets_target", "ix_record_targets_dist_token",
                    "ix_visit_targets_target", "ix_departments_branch_id",
                    "ix_persons_branch_id", "ix_persons_pool", "ix_app_sessions_last_seen",
                    "ix_audit_log_user_id", "ix_signals_code", "ix_correspondence_list",
                ):
                    self.assertIn(expected, idxs)
            finally:
                c.close()


class TestPhase10WiringGuards(unittest.TestCase):
    def _read(self, rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_tables_wired_and_ordering_preserved(self):
        self.assertIn("setSectionsMovable(True)", self._read("app/ui.py"))
        self.assertIn('ui_table.configure_table(self.sessions', self._read("app/ui.py"))
        self.assertIn('ui_table.configure_table(', self._read("app/ui_dashboard.py"))
        self.assertIn('ui_table.configure_table(', self._read("app/ui_admin.py"))
        # فحص ترتيب الأقسام حسب الترتيب اليدوي للفروع في services.departments()
        self.assertIn("Branch.sort_order", self._read("app/services.py"))
        # فحص عدم استخدام setFixedSize في BackgroundDialog
        self.assertNotIn("self.setFixedSize(width, height)", self._read("app/ui_admin.py"))


if __name__ == "__main__":
    unittest.main()
