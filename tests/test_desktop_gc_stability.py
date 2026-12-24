"""اختبارات استقرار ذاكرة واجهة سطح المكتب (PySide6 + GC) وحارس تسجيل الأعطال في main.py."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestDesktopGCStability(unittest.TestCase):
    def test_account_picker_dialog_survives_gc_cycles_without_segfault(self):
        """إعادة فتح وإغلاق AccountPickerDialog مع gc.collect() يجب ألا تسبب Access Violation / SIGSEGV."""
        script = r"""
import gc, os, sys, tempfile
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
tmp = tempfile.mkdtemp(prefix="corr_gc_test_")
os.environ["CORRESPONDENCE_DATA_DIR"] = str(Path(tmp) / "data")
sys.path.insert(0, %r)

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
from app import services as sv, ui_scope

sv.init_app()
sv.create_first_admin("admin", "مدير", "Secret123")
assert sv.authenticate("admin", "Secret123")[0]

app = QApplication([])
for _ in range(15):
    dlg = ui_scope.AccountPickerDialog()
    dlg.show()
    app.processEvents()
    dlg.reject()
    dlg.deleteLater()
    del dlg
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()

# أيضاً اختبار _AccountModel + _AccountProxy مباشرة بدون حوار
for _ in range(15):
    m = ui_scope._AccountModel([])
    p = ui_scope._AccountProxy(m)
    del p, m
    gc.collect()
print("GC_STABILITY_OK")
""" % str(ROOT)
        res = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-c", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(
            res.returncode,
            0,
            f"توقّف غير طبيعي أثناء GC (returncode={res.returncode})\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
        )
        self.assertIn("GC_STABILITY_OK", res.stdout)

    def test_main_crash_guard_uses_valid_log_dir(self):
        """main.py يجب أن يستخدم database.LOG_DIR (الموجود فعليًا) لا LOGS_DIR."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("database.LOG_DIR", src)
        self.assertNotIn("database.LOGS_DIR", src)

    def test_startup_backup_signal_uses_queued_connection(self):
        """ربط إشارة _backup_done القادمة من خيط خلفي يجب أن يستخدم QueuedConnection صراحةً."""
        src = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        self.assertIn("self._backup_done.connect(self._update_backup_note, Qt.ConnectionType.QueuedConnection)", src)

    def test_desktop_and_express_security_wiring(self):
        """التحقق من تفعيل الخمول والنسخ المشفر والتحقق من سجل التدقيق بالديسكتوب، وحماية CSRF في server.ts."""
        ui_src = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        admin_src = (ROOT / "app" / "ui_admin.py").read_text(encoding="utf-8")
        ts_src = (ROOT / "server.ts").read_text(encoding="utf-8")
        self.assertIn("class _IdleActivityFilter", ui_src)
        self.assertIn("def export_encrypted_backup", ui_src)
        self.assertIn("enforce_lockout=True", admin_src)
        self.assertIn("def verify_chain", admin_src)
        self.assertIn("function isSameOriginRequest", ts_src)

    def test_exe_packaging_includes_cryptography_and_req_sync(self):
        """التحقق من أن build_exe.bat وCorrespondenceSystem.spec يضمّنان cryptography ويزامنان requirements.txt."""
        bat_src = (ROOT / "build_exe.bat").read_text(encoding="utf-8")
        spec_src = (ROOT / "CorrespondenceSystem.spec").read_text(encoding="utf-8")
        self.assertIn("requirements.installed.txt", bat_src)
        self.assertIn("--collect-all cryptography", bat_src)
        self.assertIn("app.crypto_utils", bat_src)
        self.assertIn("collect_all('cryptography')", spec_src)
        self.assertIn("app.crypto_utils", spec_src)


if __name__ == "__main__":
    unittest.main()
