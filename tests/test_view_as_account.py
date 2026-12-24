"""«عرض حساب شخص 👤» (للمدير فقط، رؤية فقط): متأخرات الحساب المختار في مركز المتابعة والتوزيعات الإلكترونية، بإعادة استخدام نطاق العرض نفسه،
بلا تغيير حساب الدخول ولا view_mode ولا أي إجراء باسم صاحب الحساب، وبلا تأثير على بقية الشاشات."""
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from sqlalchemy import select
    from tests.test_final3_view_scope import ATT, PW, Base3, rec
    from app import clock, distribution as dist, reports, security, services as sv, viewscope, visits as vs, voyages as vo
    from app.database import AuditLog, Session, User, VoyageCategory
    from app.security import AppError, PermissionDenied
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestViewAs(Base3):
    def setUp(self):
        super().setUp()
        self.pos2 = sv.lookup_add("position", "مسؤول التدريب")
        sv.set_position_holders(self.pos2, [self.p1])                  # أحمد: عملان إضافيان
        old = clock.now() - timedelta(hours=60)

        def late(number, **tasks):                                     # مكاتبة وارد تحتاج ردًا فوريًا متأخرًا ومسندة لجهة
            return sv.save(rec(number=number, response_required=True, response_immediate=True, received_at=old), None, ATT, [], "correspondence",
                           tasks={"response": tasks})
        self.r_person = late("L-P1", person=[self.p1])
        self.r_pos2 = late("L-POS2", position=[self.pos2])
        self.r_p3 = late("L-P3", person=[self.p3])
        self.r_b2 = late("L-B2", branch=[self.b2])
        self.r_none = sv.save(rec(number="NO-TARGET"), None, ATT, [], "correspondence")
        dsave = lambda number, **targets: sv.save(rec(number=number), None, ATT, [], "correspondence", targets=targets)       # noqa: E731
        self.d_p1, self.d_pos2 = dsave("D-P1", person=[self.p1], branch=[self.b1]), dsave("D-POS2", position=[self.pos2])
        self.d_p3, self.d_b2 = dsave("D-P3", person=[self.p3]), dsave("D-B2", branch=[self.b2])
        self.uid = {u: self.user_id(u) for u in ("admin", "u_p1", "u_p3", "u_b2", "editor1", "viewer1")}

    @staticmethod
    def user_id(name):
        with Session() as s:
            return s.scalars(select(User.id).where(User.username == name)).one()

    def center_ids(self, honor=True):
        pending, done = reports.follow_up(reports.Filters(scoped=True), honor_view_as=honor)
        return {i["record_id"] for i in pending}, len(pending)

    def numbers(self, rows):
        return sorted({g["number"] for g in rows["groups"]})

    # ------------------------------------------------------------------ مركز المتابعة
    def test_follow_up_center_shows_selected_account_items_without_duplicates(self):
        self.login("admin")
        self.assertEqual(self.center_ids()[0], set())                                 # حساب المدير نفسه (mine بلا ربط): لا شيء
        viewscope.set_view_as(self.uid["u_p1"])
        ids, n = self.center_ids()
        self.assertEqual(ids, {self.r_person, self.r_pos2})                           # فرد + عمل إضافي ثانٍ (حساب بعملين إضافيين)
        self.assertEqual(n, len(ids))                                                 # بلا تكرار
        viewscope.set_view_as(self.uid["u_p3"])
        self.assertEqual(self.center_ids()[0], {self.r_p3})                           # لا تظهر متأخرات حساب آخر
        viewscope.set_view_as(self.uid["u_b2"])
        self.assertEqual(self.center_ids()[0], {self.r_b2})
        self.assertEqual(self.center_ids(honor=False)[0], set())                      # بدون opt-in: لا أثر

    def test_same_result_as_that_account_sees_itself(self):
        for user in ("u_p1", "u_p3", "u_b2"):
            self.login(user)
            own = self.center_ids(honor=False)
            self.login("admin")
            viewscope.set_view_as(self.uid[user])
            self.assertEqual(self.center_ids(), own, user)
            viewscope.clear_view_as()

    def test_overrides_admin_all_mode_only_in_the_two_places(self):
        self.login("admin", "all")
        everything = self.center_ids(honor=False)[0]
        viewscope.set_view_as(self.uid["u_p3"])
        self.assertEqual(self.center_ids()[0], {self.r_p3})
        self.assertEqual(self.center_ids(honor=False)[0], everything)                 # باقي الشاشات على «كل البيانات»
        self.assertEqual(viewscope.get_mode(), "all")

    # ------------------------------------------------------------------ التوزيعات الإلكترونية
    def test_distributions_show_what_selected_account_has_not_confirmed(self):
        self.login("u_p1")
        own = dist.electronic_page()
        self.login("admin")
        viewscope.set_view_as(self.uid["u_p1"])
        page = dist.electronic_page(honor_view_as=True)
        key = lambda p: sorted((g["number"], r["target_type"]) for g in p["groups"] for r in g["rows"])      # noqa: E731
        self.assertEqual(key(page), key(own))
        self.assertTrue(page["groups"])
        self.assertNotIn("L-P3", self.numbers(page)); self.assertNotIn("L-B2", self.numbers(page))
        follow = dist.pending_followup(honor_view_as=True)
        self.assertEqual({r["number"] for r in follow}, {"D-P1", "D-POS2"})
        self.assertEqual(len({(r["kind"], r["record_id"], r["target_type"], r["target_id"]) for r in follow}), len(follow))
        self.assertEqual(self.numbers(dist.electronic_page()), [])                    # بدون opt-in: نطاق المدير نفسه

    def test_view_as_is_read_only_and_never_acts_for_the_owner(self):
        self.login("admin")
        viewscope.set_view_as(self.uid["u_p1"])
        page = dist.electronic_page(honor_view_as=True)
        self.assertTrue(page["view_as"])
        self.assertTrue(all(r["can_confirm"] is False for g in page["groups"] for r in g["rows"]))
        row = page["groups"][0]["rows"][0]
        with self.assertRaises((AppError, PermissionDenied)):
            dist.confirm_distribution(page["groups"][0]["kind"], page["groups"][0]["record_id"], row["target_type"], row["target_id"])
        self.assertEqual(security.current().username, "admin")                         # الحساب الفعلي لم يتغير
        self.assertFalse(dist.electronic_page()["view_as"])                           # صفحة المدير العادية ليست في وضع العرض

    # ------------------------------------------------------------------ الصلاحيات والحالة
    def test_admin_only_and_active_only(self):
        for user in ("editor1", "viewer1", "u_p1"):
            self.login(user)
            with self.assertRaises(PermissionDenied):
                viewscope.list_accounts()
            with self.assertRaises(PermissionDenied):
                viewscope.set_view_as(self.uid["u_p3"])
            viewscope._VIEW_AS[self.uid[user]] = (security.current(), self.uid["u_p3"])      # حتى لو حُقن يدويًا فلا أثر لغير المدير
            self.assertIsNone(viewscope.view_as_info())
            self.assertEqual(self.center_ids()[0] & {self.r_p3}, set())
            viewscope._VIEW_AS.clear()
        self.login("admin")
        names = {a["username"] for a in viewscope.list_accounts()}
        self.assertTrue({"u_p1", "u_p3", "u_b2", "editor1", "viewer1", "admin"} <= names)
        sv.set_user_active(self.uid["u_b2"], False)
        self.assertNotIn("u_b2", {a["username"] for a in viewscope.list_accounts()})
        with self.assertRaises(AppError):
            viewscope.set_view_as(self.uid["u_b2"])

    def test_no_data_changes_and_mode_untouched(self):
        self.login("admin", "mine")
        with Session() as s:
            audit = len(s.scalars(select(AuditLog.id)).all())
        viewscope.set_view_as(self.uid["u_p1"])
        self.center_ids(); dist.electronic_page(honor_view_as=True)
        viewscope.clear_view_as()
        with Session() as s:
            self.assertEqual(len(s.scalars(select(AuditLog.id)).all()), audit)
            self.assertEqual(s.get(User, self.uid["admin"]).view_mode, "mine")

    def test_other_sections_unaffected(self):
        self.login("admin")
        before = (sorted(r.id for r in reports.search_records(reports.Filters(scoped=True), "correspondence", limit=None).rows),
                  len(sv.notifications()), len(vs.in_view_scope(vs.list_visits())), self.numbers(dist.electronic_page()))
        viewscope.set_view_as(self.uid["u_p1"])
        after = (sorted(r.id for r in reports.search_records(reports.Filters(scoped=True), "correspondence", limit=None).rows),
                 len(sv.notifications()), len(vs.in_view_scope(vs.list_visits())), self.numbers(dist.electronic_page()))
        self.assertEqual(before, after)

    def test_visits_and_voyages_follow_selected_account_in_the_center(self):
        with Session() as s, s.begin():
            cat = VoyageCategory(name="تدريب"); s.add(cat); s.flush(); cid = cat.id
        now = clock.now().replace(second=0, microsecond=0)
        voy = vo.save_voyage({"name": "ط", "category_id": cid, "topic": "م", "start_at": now - timedelta(days=3),
                              "end_at": now - timedelta(days=3, hours=-4), "member_ids": [self.p1]})
        self.login("admin")
        viewscope.set_view_as(self.uid["u_p1"])
        self.assertIn(voy, {v["id"] for v in vo.in_view_scope(vo.list_voyages(), honor_view_as=True)})
        viewscope.set_view_as(self.uid["u_p3"])
        self.assertNotIn(voy, {v["id"] for v in vo.in_view_scope(vo.list_voyages(), honor_view_as=True)})
        self.assertNotIn(voy, {v["id"] for v in vo.in_view_scope(vo.list_voyages())})


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestViewAsUI(Base3):
    def setUp(self):
        super().setUp()
        self.pos2 = sv.lookup_add("position", "مسؤول التدريب")
        sv.set_position_holders(self.pos2, [self.p1])

    def toggle(self, user):
        from app.ui_scope import ScopeToggle
        self.login(user)
        return ScopeToggle()

    def test_third_option_only_for_admin(self):
        from app.ui_scope import VIEW_AS
        admin = self.toggle("admin")
        self.assertEqual(admin.bar.buttons[VIEW_AS].text(), "عرض حساب شخص 👤")
        for user in ("editor1", "viewer1", "u_p1"):
            other = self.toggle(user)
            self.assertNotIn(VIEW_AS, other.bar.buttons, user)

    def test_picker_lists_active_accounts_with_search_and_details(self):
        from app.ui_scope import AccountPickerDialog
        self.login("admin")
        dlg = AccountPickerDialog()
        rows = {r["username"]: r for r in dlg.shown}
        self.assertIn("u_p1", rows)
        self.assertEqual(rows["u_p1"]["positions"], ["رئيس الشعبة", "مسؤول التدريب"])
        self.assertEqual((rows["u_p1"]["person"], rows["u_p1"]["branch"], rows["u_p1"]["role_label"]), ("رائد / أحمد", "فرع 1", "مشاهد"))
        dlg.search.setText("كمال")                                                    # باسم الشخص
        self.assertEqual([r["username"] for r in dlg.shown], ["u_p3"])
        dlg.search.setText("u_b2")                                                    # باسم المستخدم
        self.assertEqual([r["username"] for r in dlg.shown], ["u_b2"])
        dlg.search.setText("مسؤول التدريب")
        self.assertEqual([r["username"] for r in dlg.shown], ["u_p1"])
        dlg.search.setText("")
        model = dlg.table.model()
        self.assertGreaterEqual(model.rowCount(), 6)
        self.assertEqual([model.headerData(c, Qt.Orientation.Horizontal) for c in range(model.columnCount())], ["الحساب", "الشخص", "الفرع", "العمل الإضافي"])
        self.assertIn("غير مرتبط", [model.index(i, 1).data() for i in range(model.rowCount())])                # حساب بلا شخص

    def test_picker_sorting_resizing_and_saved_state(self):
        from unittest import mock as _m
        from app import ui
        from app.ui_scope import AccountPickerDialog
        self.login("admin")
        saved = {}
        with _m.patch.object(ui, "_state_set", lambda sec, key, val: saved.setdefault(sec, {}).__setitem__(key, val)), \
                _m.patch.object(ui, "_state_get", lambda sec, key, default: saved.get(sec, {}).get(key, default)):
            dlg = AccountPickerDialog()
            self.assertGreaterEqual(dlg.width(), 1000)
            dlg.table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
            names = [r["label"] for r in dlg.shown]
            from app import textutil as _tu
            keys = [_tu.normalize(n) for n in names]
            self.assertEqual(keys, sorted(keys, reverse=True))                                 # تنازلي صحيح
            dlg.table.setColumnWidth(2, 333)
            dlg.reject()
            self.assertEqual(saved["tables"]["view_as_picker"]["widths"][2], 333)
            self.assertEqual(saved["tables"]["view_as_picker"]["sort"], [0, 1])
            again = AccountPickerDialog()
            self.assertEqual(again.table.columnWidth(2), 333)
            self.assertEqual(again.table.horizontalHeader().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)

    def test_choose_change_cancel_and_back_to_mine_all(self):
        from PySide6.QtWidgets import QDialog
        from app import ui_scope
        from app.ui_scope import VIEW_AS
        t = self.toggle("admin")
        seen = []
        ui_scope.BUS.changed.connect(seen.append)
        uid = TestViewAs.user_id("u_p1")

        def accept(selected):
            def fake(self_dlg):
                self_dlg.selected_id = selected
                return QDialog.DialogCode.Accepted
            return mock.patch.object(ui_scope.AccountPickerDialog, "exec", fake)
        with accept(uid):
            t.bar.buttons[VIEW_AS].click()
        self.assertEqual(t.bar.value(), VIEW_AS)
        self.assertEqual(viewscope.view_as_info()["username"], "u_p1")
        self.assertIn("حساب أحمد", t.bar.buttons[VIEW_AS].text())                      # اسم الحساب المختار واضح في الزر نفسه
        self.assertIn("@u_p1", t.bar.buttons[VIEW_AS].toolTip())
        self.assertEqual(security.current().username, "admin")
        self.assertEqual(viewscope.get_mode(), "mine")                                 # لم يُحفظ كنطاق
        with accept(TestViewAs.user_id("u_p3")):
            t.bar.buttons[VIEW_AS].click()                                             # الضغط على الزر نفسه مجددًا يغيّر الحساب
        self.assertEqual(viewscope.view_as_info()["username"], "u_p3")
        self.assertIn("حساب كمال", t.bar.buttons[VIEW_AS].text())
        with mock.patch.object(ui_scope.AccountPickerDialog, "exec", lambda self_dlg: QDialog.DialogCode.Rejected):
            t.bar.buttons[VIEW_AS].click()                                             # إلغاء: لا شيء يتغير
        self.assertEqual(viewscope.view_as_info()["username"], "u_p3")
        self.assertEqual(t.bar.value(), VIEW_AS)
        t.bar.buttons["all"].click()                                                   # الرجوع يلغي الوضع
        self.assertIsNone(viewscope.view_as_info()); self.assertEqual(t.bar.buttons[VIEW_AS].text(), "عرض حساب شخص 👤"); self.assertEqual(viewscope.get_mode(), "all")
        with accept(uid):
            t.bar.buttons[VIEW_AS].click()
        t.bar.buttons["mine"].click()
        self.assertIsNone(viewscope.view_as_info()); self.assertEqual(viewscope.get_mode(), "mine")
        self.assertIn(VIEW_AS, seen)

    def test_cancel_on_first_choice_keeps_previous_option(self):
        from PySide6.QtWidgets import QDialog
        from app import ui_scope
        from app.ui_scope import VIEW_AS
        t = self.toggle("admin")
        with mock.patch.object(ui_scope.AccountPickerDialog, "exec", lambda self_dlg: QDialog.DialogCode.Rejected):
            t.bar.buttons[VIEW_AS].click()
        self.assertEqual(t.bar.value(), "mine"); self.assertIsNone(viewscope.view_as_info())

    def test_center_and_distribution_pages_follow_the_selection(self):
        from app.ui_dashboard import PendingPage
        old = clock.now() - timedelta(hours=60)
        sv.save(rec(number="L-P1", response_required=True, response_immediate=True, received_at=old), None, ATT, [], "correspondence",
                tasks={"response": {"person": [self.p1]}})
        sv.save(rec(number="L-P3", response_required=True, response_immediate=True, received_at=old), None, ATT, [], "correspondence",
                tasks={"response": {"person": [self.p3]}})
        self.login("admin")
        page = PendingPage(); page.refresh()
        self.assertEqual(page.items, []); self.assertTrue(page.btn_export.isEnabled())
        from app import ui_scope
        viewscope.set_view_as(TestViewAs.user_id("u_p1")); ui_scope.BUS.changed.emit(ui_scope.VIEW_AS)       # كما يفعل زر نطاق العرض
        self.assertEqual({i["number"] for i in page.items}, {"L-P1"})              # الصفحة تتحدّث بإشارة النطاق وحدها
        self.assertFalse(page.btn_export.isEnabled()); self.assertFalse(page.btn_report.isEnabled())
        banners = [b for b in page.findChildren(ui_banner()) if not b.isHidden()]
        self.assertEqual(len(banners), 1)
        for needle in ("حساب أحمد", "@u_p1", "الشخص: رائد / أحمد", "الفرع: فرع 1", "رئيس الشعبة", "مسؤول التدريب"):      # هوية الحساب المعروض كاملة
            self.assertIn(needle, banners[0].text())
        viewscope.set_view_as(TestViewAs.user_id("u_p3")); ui_scope.BUS.changed.emit(ui_scope.VIEW_AS)
        self.assertEqual({i["number"] for i in page.items}, {"L-P3"})
        banner = [b for b in page.findChildren(ui_banner()) if not b.isHidden()][0].text()
        self.assertIn("الشخص: كمال", banner); self.assertIn("الفرع: غير مرتبط", banner); self.assertIn("العمل الإضافي: لا يوجد", banner)
        self.assertNotIn("أحمد", banner)                                             # لا بقايا من الحساب السابق
        viewscope.clear_view_as(); ui_scope.BUS.changed.emit("mine")
        self.assertEqual(page.items, []); self.assertTrue(page.btn_export.isEnabled())
        self.assertTrue(all(b.isHidden() for b in page.findChildren(ui_banner())))


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestViewAsTopBar(Base3):
    def test_selected_account_name_fits_the_scope_row_without_hiding_options(self):
        from PySide6.QtCore import Qt
        from app import ui, ui_scope
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.addCleanup(self.app.setLayoutDirection, Qt.LayoutDirection.LeftToRight)
        self.login("admin")
        with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
            win = ui.MainWindow()
        self.addCleanup(win.close)
        win.resize(1366, 600); win.show(); self.app.processEvents()
        height = win.findChild(ui.QFrame, "topbar").height()
        viewscope.set_view_as(TestViewAs.user_id("u_p1")); ui_scope.BUS.changed.emit(ui_scope.VIEW_AS); self.app.processEvents()
        buttons = win.scope.bar.buttons
        self.assertEqual({b.geometry().y() for b in buttons.values()}, {0})                      # الخيارات الثلاثة في سطر واحد
        box = win.scope.parentWidget()
        self.assertTrue(all(b.geometry().right() <= win.scope.bar.width() for b in buttons.values()))
        self.assertLessEqual(box.width(), win.findChild(ui.QFrame, "topbar").width())
        self.assertEqual(win.findChild(ui.QFrame, "topbar").height(), height)                     # الارتفاع لم يتغير
        self.assertIn("حساب أحمد", buttons[ui_scope.VIEW_AS].text())
        self.assertEqual(win.account_strip.account.name.text().split(" (")[0], "المدير")           # حساب الدخول لم يتغير


def ui_banner():
    from app.ui_scope import ViewAsBanner
    return ViewAsBanner


if __name__ == "__main__":
    unittest.main()
