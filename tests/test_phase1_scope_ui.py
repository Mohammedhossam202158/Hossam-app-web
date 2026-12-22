"""المرحلة 1: قائمة عرض حساب شخص (أعمدة/ترتيب/حفظ)، عرض الأعمال الإضافية كاملة في الشريط العلوي، وتحديث الصفحات المخفية عند تغيير النطاق مؤجَّلًا.
اختبارات ساكنة (لا تحتاج PySide6) على المصدر؛ الاختبارات التفاعلية في test_view_as_account وtest_topbar_design."""
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"


def src(name: str) -> str:
    return (APP / name).read_text(encoding="utf-8")


class TestPhase1Static(unittest.TestCase):
    def test_picker_columns_are_account_person_branch_position_only(self):
        s = src("ui_scope.py")
        self.assertIn('COLS = ["الحساب", "الشخص", "الفرع", "العمل الإضافي"]', s)
        self.assertNotIn('"الدور", "الشخص"', s)
        self.assertNotIn('"اسم المستخدم", "الدور"', s)

    def test_picker_is_virtual_sortable_resizable_and_persistent(self):
        s = src("ui_scope.py")
        for needle in ("QTableView", "QSortFilterProxyModel", "setSortingEnabled(True)", "ResizeMode.Interactive", "setSectionsMovable(True)",
                       "_state_set(", "_state_get(", "def done("):
            self.assertIn(needle, s, needle)

    def test_account_bar_shows_all_positions_without_plus_chip(self):
        s = src("ui_account_bar.py")
        self.assertNotIn('f"+{', s)
        self.assertNotIn("CHIP_MAX", s)
        self.assertIn("FlowLayout(", s)

    def test_follow_scope_defers_hidden_pages(self):
        s = src("ui_scope.py")
        self.assertIn("_hidden_in_stack", s)
        self.assertIn("QEvent.Type.Show", s)

    def test_opening_a_page_still_refreshes_it(self):
        s = src("ui.py")
        self.assertIn("page.refresh()", s[s.index("def change_page"):s.index("def current_list")])


if __name__ == "__main__":
    unittest.main()
