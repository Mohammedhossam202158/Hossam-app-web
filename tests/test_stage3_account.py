"""المرحلة 3 (التطوير الإضافي): عرض بيانات الحساب (الحساب، الشخص، الفرع، الأعمال الإضافية) في الشريط العلوي، وتنبيه الارتباط الناقص،
ومنع المستخدم من تعديل ارتباطات حسابه بنفسه.
- الاختبارات الثابتة تعمل بلا مكتبات.  - اختبارات الخدمات والواجهة تحتاج SQLAlchemy وPySide6 (تُتخطّى لو غير مثبتة)."""
import ast
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import textutil  # noqa: E402


def source_of(file: str, name: str) -> str:
    text = (ROOT / "app" / file).read_text(encoding="utf-8")
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return ast.get_source_segment(text, node)


class TestStatic(unittest.TestCase):
    def test_account_line_format(self):
        info = {"person": "رائد / محمد أحمد", "branch": "الاتصالات", "positions": ["المتابعة", "التدريب"]}
        self.assertEqual(textutil.account_line(info), "الشخص: رائد / محمد أحمد  |  الفرع: الاتصالات  |  الأعمال الإضافية: المتابعة، التدريب")

    def test_account_line_when_unlinked(self):
        self.assertEqual(textutil.account_line({"person": "", "branch": "", "positions": []}),
                         "الشخص: غير مرتبط  |  الفرع: غير مرتبط  |  الأعمال الإضافية: لا يوجد")

    def test_account_info_is_read_only(self):
        src = source_of("viewscope.py", "account_info")
        for forbidden in ("s.begin()", "s.add(", "s.delete(", "update(", "set_mode", "user.person_id =", "user.branch_id ="):
            self.assertNotIn(forbidden, src)

    def test_only_admin_service_changes_account_links(self):
        for fn in ("set_user_link", "create_user", "update_user"):
            self.assertIn('require("manage_users")', source_of("services.py", fn), fn)

    def test_main_window_refreshes_the_account_bar(self):
        self.assertIn("_update_account_bar()", source_of("ui.py", "refresh_all"))
        self.assertIn("_update_account_bar()", source_of("ui.py", "auto_refresh"))
        init = source_of("ui.py", "MainWindow")
        self.assertIn("self.account_warn", init)
        self.assertIn("textutil.account_line(", init)


try:
    from PySide6.QtWidgets import QApplication  # noqa: F401
    from tests.test_final3_view_scope import Base3, PW  # noqa: F401
    from app import security, services as sv, viewscope
    from app.security import PermissionDenied
    HAVE_ALL = True
except Exception:                                              # pragma: no cover
    HAVE_ALL = False
    Base3 = unittest.TestCase


@unittest.skipUnless(HAVE_ALL, "يحتاج SQLAlchemy وPySide6")
class TestAccountInfo(Base3):
    """يعيد استعمال حسابات اختبارات نطاق العرض: u_p1 (فرد+فرع+عمل إضافي)، u_p3 (فرد فقط)، u_b2 (فرع فقط)، editor1/viewer1 (بلا ربط)."""

    def info(self, user):
        self.login(user)
        return viewscope.account_info()

    def test_fully_linked_account(self):
        i = self.info("u_p1")
        self.assertEqual((i["person"], i["branch"], i["positions"], i["warnings"]), ("رائد / أحمد", "فرع 1", ["رئيس الشعبة"], []))
        self.assertEqual((i["username"], i["role"]), ("u_p1", "viewer"))

    def test_person_only_has_no_warning(self):
        i = self.info("u_p3")
        self.assertEqual((i["person"], i["branch"], i["positions"], i["warnings"]), ("كمال", "", [], []))

    def test_branch_only_warns_that_positions_are_not_in_scope(self):
        i = self.info("u_b2")
        self.assertEqual((i["person"], i["branch"]), ("", "فرع 2"))
        self.assertEqual(len(i["warnings"]), 1)
        self.assertIn("بفرع فقط", i["warnings"][0])

    def test_unlinked_accounts_are_warned_for_every_role(self):
        for user in ("editor1", "viewer1", "admin"):
            i = self.info(user)
            self.assertEqual((i["person"], i["branch"], i["positions"]), ("", "", []), user)
            self.assertTrue(any("غير مرتبط" in w for w in i["warnings"]), user)

    def test_new_position_for_the_person_appears_for_the_account_and_closed_one_disappears(self):
        self.login("admin")
        extra = sv.lookup_add("position", "التدريب")
        sv.set_person_positions(self.p1, [self.pos, extra])
        self.assertEqual(self.info("u_p1")["positions"], ["التدريب", "رئيس الشعبة"])
        self.login("admin")
        sv.set_position_holders(self.pos, [])
        self.assertEqual(self.info("u_p1")["positions"], ["التدريب"])

    def test_inactive_person_or_branch_is_warned(self):
        self.login("admin")
        sv.lookup_set_active("person", self.p1, False)
        self.assertTrue(any("معطّل" in w for w in self.info("u_p1")["warnings"]))
        self.login("admin")
        sv.lookup_set_active("branch", self.b2, False)
        self.assertTrue(any("الفرع المرتبط بحسابك معطّل" in w for w in self.info("u_b2")["warnings"]))

    def test_info_does_not_depend_on_view_mode(self):
        self.login("u_p1")
        before = viewscope.account_info()
        viewscope.set_mode("all")
        self.assertEqual(viewscope.account_info(), before)

    def test_users_cannot_change_their_own_links(self):
        uid = {r["username"]: r["id"] for r in sv.list_users()} if hasattr(sv, "list_users") else {}
        for user in ("u_p1", "u_p3", "editor1", "viewer1"):
            self.login(user)
            with self.assertRaises(PermissionDenied):
                sv.set_user_link(uid.get(user, 1), None, None)

    def test_main_window_shows_account_data_and_warning_button(self):
        from app import ui
        for user, linked in (("u_p1", True), ("editor1", False)):
            self.login(user)
            with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
                win = ui.MainWindow()
            text = win.account_strip.all_text()
            self.assertIn(user, text)
            if linked:
                for needle in ("رائد / أحمد", "فرع 1", "رئيس الشعبة"):
                    self.assertIn(needle, text)
                self.assertTrue(win.account_warn.isHidden())
            else:
                self.assertIn("غير مرتبط", text)
                self.assertFalse(win.account_warn.isHidden())
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
