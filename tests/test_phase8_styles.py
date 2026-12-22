"""المرحلة 8: قاعدة ألوان حالتي الرد والاطلاع (أحمر حتى الإنجاز) + فحوص ثابتة أن الواجهة تستعملها ولا تعيد الألوان القديمة.
بلا SQLAlchemy ولا PySide6.   التشغيل:  python -m unittest tests.test_phase8_styles -v"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import dist_rules as dr  # noqa: E402
from app import status_style as ss  # noqa: E402
from app import workflow  # noqa: E402


def source_of(file: str, func: str) -> str:
    src = (ROOT / "app" / file).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == func:
            return ast.get_source_segment(src, node)
    raise AssertionError(f"{file}:{func} غير موجودة")


def source_containing(file: str, func: str, needle: str) -> str:
    """مصدر أول دالة بهذا الاسم تحوي النص (دوال مثل refresh متكررة في أكثر من صنف)."""
    src = (ROOT / "app" / file).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == func and needle in ast.get_source_segment(src, node):
            return ast.get_source_segment(src, node)
    raise AssertionError(f"{file}:{func} بلا «{needle}»")


class TestResponseColor(unittest.TestCase):
    def test_red_until_replied_then_green(self):
        self.assertEqual(ss.response_color(True, False), ss.RED)
        self.assertEqual(ss.response_color(True, True), ss.GREEN)

    def test_not_required_is_neutral_not_red(self):
        self.assertEqual(ss.response_color(False, False), ss.GRAY)
        self.assertEqual(ss.response_color(False, True), ss.GRAY)

    def test_every_pending_workflow_state_is_red_while_text_distinguishes_them(self):
        for state in (workflow.PENDING, workflow.DUE_SOON, workflow.OVERDUE, workflow.MISSING):
            self.assertEqual(ss.response_color(True, state == workflow.COMPLETED), ss.RED, state)
            self.assertTrue(workflow.STATE_LABELS[state])                         # النص باقٍ ومعناه لم يتغير
        self.assertEqual(ss.response_color(True, workflow.COMPLETED == workflow.COMPLETED), ss.GREEN)


class TestSeenAndReviewColors(unittest.TestCase):
    def test_seen_by_co(self):
        self.assertEqual((ss.seen_color(False), ss.seen_color(True)), (ss.RED, ss.GREEN))

    def test_distribution_review_red_until_confirmed_and_open_is_not_confirm(self):
        self.assertEqual(ss.review_color(dr.NEW), ss.RED)
        self.assertEqual(ss.review_color(dr.OPENED), ss.RED)                       # فتح المرفق وحده لا يُنهي الأحمر
        self.assertEqual(ss.review_color(dr.CONFIRMED), ss.GREEN)

    def test_summary_text_and_color(self):
        self.assertEqual(ss.review_summary(0, 0), ("", ss.GRAY))                  # لا توزيع إلكتروني: لا شيء يُعرض
        self.assertEqual(ss.review_summary(0, 3), ("⏳ لم يُؤكَّد الاطلاع (0/3)", ss.RED))
        self.assertEqual(ss.review_summary(2, 3), ("⏳ تأكيد الاطلاع جزئي (2/3)", ss.RED))
        self.assertEqual(ss.review_summary(3, 3), ("✔ تم تأكيد الاطلاع (3/3)", ss.GREEN))

    def test_response_and_review_are_separate_concepts(self):
        # حالة رد منجزة مع اطلاع غير مؤكَّد: ألوان مستقلة (لا تأثير لأحدهما في الآخر)
        self.assertNotEqual(ss.response_color(True, True), ss.review_color(dr.OPENED))

    def test_palette_is_the_existing_ui_palette(self):
        self.assertEqual(ss.RED, workflow.STATE_COLORS[workflow.OVERDUE])           # أحمر المتأخر الحالي نفسه
        self.assertEqual({ss.RED, ss.GREEN, ss.GRAY}, {"#c62828", "#15803d", "#64748b"})


class TestUiUsesTheRules(unittest.TestCase):
    """فحوص ثابتة على الأكواد: الواجهة تستعمل القاعدة ولا تعود للون الأصفر/البرتقالي للرد أو للاطلاع."""

    def test_response_cell_uses_rule_not_amber(self):
        src = source_of("ui.py", "_response_cell")
        self.assertIn("status_style.response_color(True, False)", src)
        self.assertIn("status_style.response_color(True, True)", src)
        self.assertNotIn("#b45309", src)

    def test_seen_column_uses_rule(self):
        src = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        self.assertIn('status_style.seen_color(r.seen_by_co)', src)
        self.assertNotIn('"#15803d" if r.seen_by_co else "#b45309"', src)

    def test_response_task_table_red_until_done_present_unchanged(self):
        src = source_containing("ui.py", "refresh", "list_presentations")
        self.assertIn('status_style.response_color(True, finished)', src)
        self.assertIn('self.purpose != "response"', src)
        self.assertIn('"#15803d" if finished else "#b45309"', src)                    # العرض بلونه الحالي

    def test_distribution_screens_use_review_color(self):
        self.assertIn("status_style.review_color", (ROOT / "app" / "ui_distribution.py").read_text(encoding="utf-8"))
        page = source_of("ui_distribution.py", "_fill")                              # صفحة «التوزيعات الإلكترونية» (انتقلت من مركز المتابعة)
        self.assertIn("status_style.review_color", page)
        self.assertNotIn("#d97706", page)                                           # لا برتقالي لحالة «فُتح ولم يُؤكَّد»

    def test_record_form_shows_review_summary_separately(self):
        src = source_of("ui.py", "_show_review")
        self.assertIn("status_style.review_summary", src)
        self.assertIn("record_review", src)

    def test_presentation_colors_unchanged(self):
        src = (ROOT / "app" / "ui_dashboard.py").read_text(encoding="utf-8")
        self.assertIn('"#b45309" if it["state"] == workflow.PENDING else workflow.STATE_COLORS.get(it["state"])', src)


if __name__ == "__main__":
    unittest.main()
