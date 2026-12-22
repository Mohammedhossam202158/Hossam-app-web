"""المرحلة 2 (الخطة الجديدة): فحوص ثابتة (بلا SQLAlchemy ولا PySide6): حذف دور «مستلم التوزيعات»، ربط الفرد والفرع معًا، نطاق الرؤية في
الخلفية، وتعديل بيانات المستخدم. التشغيل:  python -m unittest tests.test_p2_static -v"""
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


def assigned(name: str, file: str):
    for node in ast.parse(src(file)).body:
        target = node.target if isinstance(node, ast.AnnAssign) else (node.targets[0] if isinstance(node, ast.Assign) else None)
        if getattr(target, "id", "") == name:
            return node.value
    raise AssertionError(name)


class TestRolesAndPermissions(unittest.TestCase):
    def test_recipient_role_is_gone_and_only_three_roles_remain(self):
        roles = assigned("ROLES", "security.py")
        self.assertEqual({k.value for k in roles.keys}, {"admin", "editor", "viewer"})
        self.assertNotIn("recipient", func("authenticate", "services.py"))
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("recipient", main)
        self.assertNotIn("RecipientWindow", main + src("ui_distribution.py") + src("ui.py"))

    def test_permission_sets_reference_only_existing_roles_and_admin_keeps_management(self):
        perms = assigned("PERMISSIONS", "security.py")
        roles = {k.value for k in assigned("ROLES", "security.py").keys}
        table = {k.value: {e.value for e in v.args[0].elts} for k, v in zip(perms.keys, perms.values)}
        for name, allowed in table.items():
            self.assertTrue(allowed <= roles, f"{name}: دور غير معرّف {allowed - roles}")
        self.assertEqual(table["distribution_receive"], {"admin", "editor", "viewer"})
        self.assertEqual(table["manage_users"], {"admin"})                                   # الربط لا يمنح صلاحيات إدارية
        self.assertEqual(table["view_audit"], {"admin"})
        self.assertEqual(table["restore"], {"admin"})

    def test_legacy_recipient_accounts_are_migrated_safely(self):
        mig = src("migrations.py")
        self.assertIn("UPDATE users SET role = 'viewer', is_active = 0 WHERE role = 'recipient'", mig)


class TestLinking(unittest.TestCase):
    def test_person_and_branch_can_be_chosen_together(self):
        self.assertNotIn("validate_account_links", src("dist_rules.py") + src("services.py"))
        params = [a.arg for a in ast.parse(func("_check_links", "services.py")).body[0].args.args]
        self.assertEqual(params, ["s", "person_id", "branch_id"])                             # لا دور في التحقق: لا قيد يربط الدور بالربط
        combos = func("_link_combos", "ui_admin.py")
        self.assertNotIn("blockSignals", combos)                                              # اختيار أحدهما لا يفرّغ الآخر
        self.assertNotIn("currentIndexChanged", combos)

    def test_scope_union_is_computed_from_both_links(self):
        scope = func("_scope", "distribution.py")
        self.assertIn("user.person_id", scope)
        self.assertIn("user.branch_id", scope)
        self.assertIn("dist_rules.build_scope(person_id, user.branch_id, held, departments)", scope)


class TestBackendScope(unittest.TestCase):
    def test_visible_scope_follows_the_unified_view_mode_not_the_role(self):
        """الخطة النهائية 3.5: النطاق باختيار «ما يخص حسابي/كل البيانات» لكل الأدوار (لا استثناء للمدير)، ومنطقه في viewscope."""
        body = func("_visible_scope", "distribution.py")
        self.assertNotIn('me.role == "admin"', body)
        self.assertIn("viewscope.visible_scope(s, me", body)                 # + honor_view_as (عرض حساب شخص للمدير)
        vs_body = (ROOT / "app" / "viewscope.py").read_text(encoding="utf-8")
        self.assertIn("user.view_mode == ALL", vs_body)
        self.assertIn("return None", vs_body)

    def test_every_listing_of_distributions_applies_the_scope(self):
        for name in ("follow_up", "list_events", "record_review"):
            body = func(name, "distribution.py")
            self.assertIn("_visible_scope(s, me", body, name)
            self.assertIn("dist_rules.in_scope(scope,", body, name)
        for name in ("my_distributions", "record_attachments", "open_distribution_attachment", "confirm_distribution"):
            self.assertIn("_scope(s, user)" if name in ("my_distributions", "confirm_distribution") else "_mine_on_record(s, user", func(name, "distribution.py"), name)

    def test_follow_up_scope_filters_before_summary_and_events(self):
        body = func("follow_up", "distribution.py")
        self.assertLess(body.index("_visible_scope(s, me"), body.index("tokens = "))          # التصفية قبل جلب الأحداث والمؤشرات
        self.assertLess(body.index("dist_rules.in_scope"), body.index("dist_rules.summarize"))


class TestEditUser(unittest.TestCase):
    def test_update_user_service_rules(self):
        body = func("update_user", "services.py")
        for needle in ('require("manage_users")', "_validate_username(username)", "func.lower(User.username) == new_name.lower()",
                       "User.id != user.id", "RecordOpen.__table__.update()", '_audit(s, "user_update"', "security.login(CurrentUser("):
            self.assertIn(needle, body, needle)
        for forbidden in ("password_hash", "user.role =", "person_id =", "branch_id =", "is_active ="):
            self.assertNotIn(forbidden, body, forbidden)                                        # لا يمس كلمة السر ولا الدور ولا الربط ولا الحالة

    def test_users_page_has_edit_button_and_dialog(self):
        page = src("ui_admin.py")
        self.assertIn("class EditUserDialog(QDialog):", page)
        self.assertIn('make_button("تعديل البيانات", self.edit_user)', page)
        self.assertIn("sv.update_user(self.user.id, self.username.text(), self.full_name.text())", page)
        self.assertIn('"user_update": "تعديل بيانات مستخدم"', page)


if __name__ == "__main__":
    unittest.main()
