"""مساعد اختبارات: كثير من الاختبارات القديمة تفترض أن الحساب يرى كل البيانات (قبل «نطاق العرض» الموحّد). هذا يعيد ذلك السلوك لصفها بلا لمس
منطق البرنامج: يستبدل viewscope.visible_scope/related_records بنسخة «كل البيانات» طوال الاختبار. اختبارات النطاق نفسها لا تستعمله."""
from unittest import mock


def see_all(testcase) -> None:
    from app import viewscope
    for target, ret in (("visible_scope", None), ("related_records", None)):
        patcher = mock.patch.object(viewscope, target, lambda *a, **k: ret)
        patcher.start()
        testcase.addCleanup(patcher.stop)


def no_modal(testcase) -> None:
    """يمنع تعليق الاختبار بنافذة رسالة مودال: أي رسالة تحذير/خطأ من الواجهة تتحول إلى فشل صريح بنصها."""
    from PySide6.QtWidgets import QMessageBox

    def boom(*args, **kwargs):
        raise AssertionError("ظهرت نافذة رسالة: " + " | ".join(str(a) for a in args[1:3]))
    for name in ("warning", "critical", "information"):
        patcher = mock.patch.object(QMessageBox, name, boom)
        patcher.start()
        testcase.addCleanup(patcher.stop)
