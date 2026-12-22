"""نقطة تشغيل البرنامج: python main.py"""
import faulthandler
import logging
import sys
import threading

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from app import database, services

_CRASH_FH = None


def _install_crash_guards() -> None:
    """حماية ضد الإغلاق الصامت: يسجّل أي استثناء غير معالج في السجل ويفعّل faulthandler للأعطال الأصلية."""
    global _CRASH_FH
    try:
        database.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        _CRASH_FH = open(database.LOGS_DIR / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=_CRASH_FH, all_threads=True)
    except Exception:
        pass

    def _excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logging.getLogger(__name__).critical("خطأ غير معالج في الواجهة", exc_info=(exc_type, exc_value, exc_tb))
        try:
            if QApplication.instance() is not None:
                QMessageBox.warning(None, "تنبيه", "حدث خطأ غير متوقع وتم تسجيله في ملف السجل (logs/application.log).")
        except Exception:
            pass

    def _thread_excepthook(args):
        logging.getLogger(__name__).critical("خطأ غير معالج في خيط خلفي (%s)", getattr(args.thread, "name", "?"),
                                             exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def main() -> None:
    _install_crash_guards()
    try:
        services.init_app()  # إنشاء المجلدات وقاعدة البيانات (مع ترحيل آمن وبنسخة احتياطية)
    except Exception:
        logging.getLogger(__name__).exception("فشل تجهيز قاعدة البيانات")
        app = QApplication(sys.argv)
        QMessageBox.critical(None, "خطأ", "تعذّر تجهيز قاعدة البيانات. لم يتم حذف أي بيانات. "
                                          "راجع الملف logs/application.log، وستجد نسخة احتياطية في data/backups.")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("CorrespondenceSystem")
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    # ثيم فاتح ثابت (حتى لا تتأثر الألوان بالوضع الداكن في ويندوز)
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in [(QPalette.ColorRole.Window, "#eef2f7"), (QPalette.ColorRole.WindowText, "#1f2937"),
                        (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.AlternateBase, "#f3f7fc"),
                        (QPalette.ColorRole.Text, "#1f2937"), (QPalette.ColorRole.Button, "#e5ebf3"),
                        (QPalette.ColorRole.ButtonText, "#1f2937"), (QPalette.ColorRole.Highlight, "#1e88e5"),
                        (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.ToolTipBase, "#ffffff"),
                        (QPalette.ColorRole.ToolTipText, "#1f2937"), (QPalette.ColorRole.PlaceholderText, "#7b8794")]:
        palette.setColor(role, QColor(color))
    app.setPalette(palette)

    from app import ui, ui_admin

    ui.apply_app_font(app)
    app.setWindowIcon(ui.app_icon())
    if sys.platform == "win32":   # حتى تظهر أيقونة المركب في شريط المهام
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SigmAlQadeer.CorrespondenceSystem")
        except Exception:
            pass

    ui.install_wheel_guard(app)
    while True:
        # أول تشغيل: إنشاء المدير. بعد ذلك: تسجيل الدخول.
        dialog = ui_admin.LoginDialog() if services.has_users() else ui_admin.FirstRunDialog()
        rc = dialog.exec()
        if rc == 2:             # تمت استعادة نسخة احتياطية من شاشة أول تشغيل: نعيد فحص المستخدمين وتظهر شاشة الدخول
            continue
        if not rc:
            sys.exit(0)
        window = ui.MainWindow()
        window.showMaximized()
        code = app.exec()
        if code != ui.RESTART_CODE:  # خروج عادي
            sys.exit(code)
        window.deleteLater()  # تسجيل خروج: العودة لشاشة الدخول


if __name__ == "__main__":
    main()
