"""اختبارات المرحلة التاسعة + إصلاحات الاستقرار:
- الإشعارات: تصفير العدادات عند «تعليم الكل كمقروء»، استقلالية الحسابات، إزالة «Seen by CO / شاهدها القائد» من واجهة الإشعارات.
- النسخة السريعة والاستعادة: ملف ZIP سليم، رفض الملفات الفارغة/التالفة، حماية WAL والأقفال، وعدم تعديل القاعدة الحقيقية (نسخ تجريبية فقط).
- إصلاح تسريب إشارات BUS.changed وتثبيت requirements.txt.
"""
from __future__ import annotations

import ast
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestPhase9StaticAndStructure(unittest.TestCase):
    def _read(self, rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_notifications_removed_seen_by_co_and_counts_unread(self):
        sv_src = self._read("app/services.py")
        self.assertIn('_NOTIFY = ("create", "response_complete")', sv_src)

        ui_src = self._read("app/ui_dashboard.py")
        tree = ast.parse(ui_src)
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "NotificationsPage")
        cls_src = ast.get_source_segment(ui_src, cls) or ""
        self.assertNotIn("Seen by CO", cls_src)
        self.assertNotIn("شاهدها القائد", cls_src)
        self.assertIn('n["unread"]', cls_src)

    def test_quick_backup_uses_zip_and_restore_cleans_wal(self):
        sv_src = self._read("app/services.py")
        self.assertIn("def quick_backup(", sv_src)
        tree = ast.parse(sv_src)
        for fname in ("restore_backup", "restore_from_archive"):
            fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fname)
            fn_src = ast.get_source_segment(sv_src, fn) or ""
            self.assertIn("db_lock()", fn_src, fname)
            self.assertIn('"-wal"', fn_src, fname)
            self.assertIn('"-shm"', fn_src, fname)
            self.assertIn("_ensure_no_other_sessions()", fn_src, fname)

        ui_src = self._read("app/ui.py")
        self.assertIn("sv.quick_backup(", ui_src)

    def test_bus_disconnect_and_no_duplicate_mainwindow_connect(self):
        scope_src = self._read("app/ui_scope.py")
        self.assertIn("_safe_disconnect(BUS.changed", scope_src)
        self.assertGreaterEqual(scope_src.count("_safe_disconnect(BUS.changed"), 3)

        ui_src = self._read("app/ui.py")
        self.assertNotIn("BUS.changed.connect(", ui_src)
        self.assertIn("_run_startup_backups", ui_src)

    def test_requirements_are_pinned(self):
        lines = [ln.strip() for ln in self._read("requirements.txt").splitlines() if ln.strip() and not ln.strip().startswith("#")]
        self.assertGreaterEqual(len(lines), 5)
        for ln in lines:
            self.assertTrue(any(op in ln for op in ("==", ">=", "<=", "~=")), f"Unpinned requirement: {ln}")


class TestArchiveValidationPure(unittest.TestCase):
    """اختبارات التحقق من ملفات ZIP الفارغة أو التالفة على مجلد مؤقت (بدون SQLAlchemy)."""

    def test_check_database_rejects_empty_and_corrupt_files(self):
        from app import migrations
        from app.security import AppError

        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            empty_db = p / "empty.db"
            empty_db.write_bytes(b"")
            with self.assertRaises(AppError):
                migrations.check_database(empty_db)

            junk_db = p / "junk.db"
            junk_db.write_bytes(b"not a sqlite database")
            with self.assertRaises(AppError):
                migrations.check_database(junk_db)

            # قاعدة SQLite سليمة لكن بدون جدول correspondence
            other_db = p / "other.db"
            c = sqlite3.connect(other_db)
            c.execute("CREATE TABLE foo (id INTEGER PRIMARY KEY)")
            c.commit()
            c.close()
            with self.assertRaises(AppError):
                migrations.check_database(other_db)

            # قاعدة SQLite سليمة وفيها جدول correspondence
            good_db = p / "good.db"
            c = sqlite3.connect(good_db)
            c.execute("CREATE TABLE correspondence (id INTEGER PRIMARY KEY)")
            c.commit()
            c.close()
            migrations.check_database(good_db)

    def test_inspect_backup_archive_rejects_empty_and_invalid_zips(self):
        try:
            from app import services as sv
            from app.security import AppError
        except ImportError:
            self.skipTest("SQLAlchemy not installed in this environment")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            # 1. ملف 0 بايت
            zero = p / "zero.zip"
            zero.write_bytes(b"")
            with self.assertRaises(AppError):
                sv.inspect_backup_archive(zero)

            # 2. أرشيف ZIP فارغ تمامًا
            empty_zip = p / "empty.zip"
            with zipfile.ZipFile(empty_zip, "w"):
                pass
            with self.assertRaises(AppError):
                sv.inspect_backup_archive(empty_zip)

            # 3. أرشيف يحتوي correspondence.db فارغ (0 بايت)
            empty_db_zip = p / "empty_db.zip"
            with zipfile.ZipFile(empty_db_zip, "w") as z:
                z.writestr("correspondence.db", b"")
                z.writestr("manifest.json", json.dumps({"app": "CorrespondenceSystem"}))
            with self.assertRaises(AppError):
                sv.inspect_backup_archive(empty_db_zip)

            # 4. أرشيف ببيانات تعريف تالفة
            bad_manifest = p / "bad_manifest.zip"
            with zipfile.ZipFile(bad_manifest, "w") as z:
                z.writestr("correspondence.db", b"1234")
                z.writestr("manifest.json", "{not valid json")
            with self.assertRaises(AppError):
                sv.inspect_backup_archive(bad_manifest)


if __name__ == "__main__":
    unittest.main()
