"""المرحلة 1 (الخطة الجديدة): فحوص ثابتة على الأكواد (لا تحتاج SQLAlchemy ولا PySide6): الاسم الجديد «الأعمال الإضافية» في كل مكان،
لا خانة توزيع إلكتروني يدوية، العمل الإضافي هدف عرض ورد فعلي، وحماية سجل التعديلات.
التشغيل:  python -m unittest tests.test_p1_static -v"""
import ast
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def src(name: str) -> str:
    return (ROOT / "app" / name).read_text(encoding="utf-8")


def func(name: str, file: str) -> str:
    text = src(file)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node)
    raise AssertionError(f"{file}:{name}")


class TestRename(unittest.TestCase):
    def test_old_name_is_gone_from_every_module(self):
        for path in sorted((ROOT / "app").glob("*.py")) + [ROOT / "main.py"]:
            self.assertEqual(re.findall("وظيف|وظائف", path.read_text(encoding="utf-8")), [], f"{path.name} يذكر الاسم القديم")

    def test_new_name_used_for_the_list_and_labels(self):
        self.assertIn('"position": (Position, "الأعمال الإضافية")', src("services.py"))
        self.assertIn('"position": "عمل إضافي"', src("dist_rules.py"))
        self.assertIn('"position": "عمل إضافي"', src("reports.py"))


class TestAutomaticElectronicDistribution(unittest.TestCase):
    def test_no_manual_checkbox_in_the_record_form(self):
        ui = src("ui.py")
        self.assertNotIn("self.electronic", ui)
        self.assertNotIn("توزيع إلكتروني (يفتح المستلم", ui)
        self.assertNotIn('targets["electronic"]', ui)

    def test_new_recipients_are_always_electronic_and_logged(self):
        body = func("_set_record_targets", "services.py")
        self.assertIn("electronic=True", body)
        self.assertIn('action="added"', body)
        self.assertIn('action="removed"', body)
        self.assertIn("token = uuid.uuid4().hex", body)
        self.assertNotIn('targets.get("electronic")', body)
        self.assertIn("بلا مرفق", body)                                                # لا توزيع بلا مرفق
        # الموجود لا يُعاد إنشاؤه: الإنشاء فقط لمفاتيح غير موجودة في current
        self.assertIn("new_keys = [key for key in wanted if key not in current]", body)

    def test_save_no_longer_has_electronic_switches(self):
        save = func("save", "services.py")
        for needle in ("old_electronic", "new_electronic", 'targets.get("electronic")', "نوع التوزيع"):
            self.assertNotIn(needle, save)

    def test_removed_recipient_is_logged_and_events_are_never_deleted(self):
        body = func("_set_record_targets", "services.py")
        removal = body[body.index("for key, row in current.items()"):]
        self.assertIn("RecordTargetLog(", removal)
        self.assertNotIn("DistributionEvent", body)                                   # لا يلمس أحداث الفتح والتأكيد
        guard = func("_guard_distribution_events", "database.py")
        self.assertEqual(guard.count("RecordTargetLog"), 2)                           # حماية التعديل والحذف تشمل سجل التعديلات

    def test_deadline_starts_at_each_recipients_own_entry_time(self):
        body = func("_set_record_targets", "services.py")
        self.assertEqual(body.count("electronic_at=now"), 1)                          # يُعيَّن عند الإنشاء فقط (لا في تحديث الموجود)
        self.assertNotIn("row.electronic_at", body)


class TestAdditionalWorksInPresentationAndResponse(unittest.TestCase):
    def test_task_functions_use_task_targets_not_the_visits_targets(self):
        text = src("services.py")
        region = text[text.index("def get_task_selection"):]
        self.assertEqual(re.findall(r"(?<![A-Z_])TARGETS(?![A-Z_])", region), [], "العرض والرد ما زالا على TARGETS ثلاثي الأنواع")
        self.assertIn("TASK_TARGETS = DIST_TARGETS", text)
        self.assertIn("TASK_TARGETS)", func("_assign_in_session", "services.py"))

    def test_form_has_additional_works_for_both_present_and_response(self):
        ui = src("ui.py")
        for needle in ("self.pres_positions", "self.resp_positions",
                       "self._sel(self.pres_branches, self.pres_departments, self.pres_officers, self.pres_positions)",
                       "self._sel(self.resp_branches, self.resp_departments, self.resp_officers, self.resp_positions)",
                       "self._sel(self.branches, self.departments, self.officers, self.positions)"):
            self.assertTrue(needle in ui, needle)                                      # (assertTrue كي لا تُطبع الملفات كلها عند الفشل)
        self.assertIn('("العمل الإضافي", self.pres_positions)', ui)
        self.assertIn('("العمل الإضافي", self.resp_positions)', ui)
        sel = func("_sel", "ui.py")
        self.assertIn('"position"', sel)
        self.assertIn('("branch", "department", "person", "position")', ui)             # تحميل المهام المحفوظة يشمل العمل الإضافي
        assign = func("assign", "ui.py")
        self.assertIn('"position": "الأعمال الإضافية"', assign)

    def test_reports_filter_by_additional_work_everywhere(self):
        rep = src("reports.py")
        self.assertIn("position_id: int | None = None", rep)
        self.assertIn("_target_filters(f)", func("_apply_sql", "reports.py"))
        self.assertIn("_target_filters(f)", func("_task_allowed", "reports.py"))
        self.assertNotIn("f.person_id", func("_apply_sql", "reports.py"))
        ui = src("ui.py")
        self.assertIn("position_id=self.position.currentData()", ui)
        self.assertIn('("العمل الإضافي", self.position)', ui)


if __name__ == "__main__":
    unittest.main()
