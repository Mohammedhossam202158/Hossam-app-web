"""المرحلة 3 (الخطة النهائية): نطاق العرض الموحّد (ما يخص حسابي فقط / عرض جميع البيانات) لمركز المتابعة والتوزيعات الإلكترونية والإشعارات،
حفظه لكل حساب، تزامنه بين الأماكن الثلاثة، عدم منحه أي صلاحية، واستثناء المكاتبات والإشارات العادية؛ وإلغاء المهلة وفصل الفتح عن التأكيد."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(tempfile.mkdtemp(prefix="corr_test_")) / "data"))

from app import migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestMigration23(unittest.TestCase):
    def test_view_mode_column_defaults_to_mine_and_keeps_users(self):
        tmp = Path(tempfile.mkdtemp(prefix="mig23_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        db = legacy_db_at(22, tmp)
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO users (username, full_name, password_hash, role, is_active, created_at) VALUES ('old1', 'قديم', 'h', 'viewer', 1, '2026-01-01 00:00:00')")
        conn.commit(); conn.close()
        self.assertIsNotNone(migrations.run(db, tmp / "b"))
        conn = sqlite3.connect(db)
        self.assertEqual(conn.execute("SELECT username, role, view_mode FROM users WHERE username='old1'").fetchone(), ("old1", "viewer", "mine"))
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        conn.close()
        self.assertEqual(migrations.LATEST, 28)


try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text

    from app import clock, distribution as dist, reports, security, services as sv, viewscope, visits as vs, voyages as vo
    from app.database import Base, DistributionEvent, RecordTarget, Session, User, VoyageCategory
    from app.security import AppError, PermissionDenied

PW = "secret123"
ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class Base3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        sv.init_app()

    def setUp(self):
        from tests import scopehelper
        scopehelper.no_modal(self)
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
            s.execute(text("DELETE FROM users WHERE username <> 'admin'"))
            s.execute(text("UPDATE users SET view_mode = 'mine'"))
        users = Base.metadata.tables["users"]
        with Session() as s:
            has_admin = s.scalars(select(users.c.id).where(users.c.username == "admin")).first() is not None
        if not has_admin:
            sv.create_first_admin("admin", "المدير", PW)
        self.login("admin")
        self.b1, self.b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
        self.d1 = sv.lookup_add("department", "قسم 1", self.b1)
        self.p1 = sv.lookup_add("person", "أحمد", self.b1, rank="رائد", in_both=True)
        self.p2 = sv.lookup_add("person", "بلال", self.b1, in_both=True)
        self.p3 = sv.lookup_add("person", "كمال", self.b2, in_both=True)
        self.pos = sv.lookup_add("position", "رئيس الشعبة")
        sv.set_position_holders(self.pos, [self.p1])
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1, branch_id=self.b1)      # فرد + فرع + عمل إضافي
        sv.create_user("u_p3", "حساب كمال", PW, "editor", person_id=self.p3)
        sv.create_user("u_b2", "حساب فرع", PW, "viewer", branch_id=self.b2)
        sv.create_user("editor1", "محرر", PW, "editor")
        sv.create_user("viewer1", "مشاهد", PW, "viewer")
        self.login("admin")

    def login(self, username, mode=None):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if mode:
            viewscope.set_mode(mode)

    def open_att(self, kind, rid):
        att_id = dist.record_attachments(kind, rid)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment(kind, rid, att_id)


class TestModeStorage(Base3):
    def test_default_is_mine_for_every_role_including_admin(self):
        for user in ("admin", "u_p1", "editor1", "viewer1"):
            self.login(user)
            self.assertEqual(viewscope.get_mode(), "mine", user)

    def test_saved_per_account_and_survives_a_new_session(self):
        self.login("viewer1", "all")
        self.login("editor1")
        self.assertEqual(viewscope.get_mode(), "mine")                                   # مستقل لكل حساب
        self.login("viewer1")                                                            # «إغلاق البرنامج وإعادة فتحه»
        self.assertEqual(viewscope.get_mode(), "all")
        with Session() as s:
            self.assertEqual(s.scalar(select(User.view_mode).where(User.username == "viewer1")), "all")

    def test_every_role_can_change_it_and_bad_values_are_rejected(self):
        for user in ("admin", "editor1", "viewer1"):
            self.login(user)
            self.assertEqual(viewscope.set_mode("all"), "all")
            self.assertEqual(viewscope.set_mode("mine"), "mine")
        with self.assertRaises(AppError):
            viewscope.set_mode("everything")
        security.logout() if hasattr(security, "logout") else None

    def test_all_mode_grants_no_permissions(self):
        self.login("viewer1", "all")
        for call in (lambda: sv.save(rec(number="X"), None, ATT, [], "correspondence"), lambda: sv.lookup_add("person", "ممنوع", in_both=True),
                     lambda: dist.export_follow_up("all"), lambda: sv.create_user("hack", "x", PW, "admin")):
            with self.assertRaises(PermissionDenied):
                call()
        self.login("editor1", "all")
        with self.assertRaises(PermissionDenied):
            sv.create_user("hack2", "x", PW, "admin")                                    # المحرر يبقى بلا صلاحيات الإدارة
        self.assertTrue(sv.save(rec(number="OK"), None, ATT, [], "correspondence"))      # وصلاحياته الحالية كما هي

    def test_changing_mode_does_not_touch_data_or_confirmations(self):
        rid = sv.save(rec(number="D1"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        self.login("u_p1"); self.open_att("correspondence", rid)
        dist.confirm_distribution("correspondence", rid, "person", self.p1)
        def snapshot():
            with Session() as s:
                return (s.scalar(text("select count(*) from correspondence")), s.scalar(text("select count(*) from record_targets")),
                        s.scalar(text("select count(*) from distribution_events")), s.scalar(text("select count(*) from audit_log")))
        before = snapshot()
        for mode in ("all", "mine", "all"):
            viewscope.set_mode(mode)
            dist.electronic_page(); reports.follow_up(reports.Filters()); sv.notifications()
        self.assertEqual(snapshot(), before)


class TestDistributionsScope(Base3):
    def setUp(self):
        super().setUp()
        self.r_person = sv.save(rec(number="PER"), None, ATT, [], "correspondence", targets={"person": [self.p2]})        # فرد زميل
        self.r_mine = sv.save(rec(number="MINE"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        self.r_branch = sv.save(rec(number="BR"), None, ATT, [], "correspondence", targets={"branch": [self.b1]})
        self.r_dept = sv.save(rec(number="DEP"), None, ATT, [], "signal", targets={"department": [self.d1]})
        self.r_pos = sv.save(rec(number="POS"), None, ATT, [], "correspondence", targets={"position": [self.pos]})
        self.r_other = sv.save(rec(number="OTH"), None, ATT, [], "correspondence", targets={"person": [self.p3], "branch": [self.b2]})
        self.r_all = sv.save(rec(number="MULTI"), None, ATT, [], "correspondence", targets={"person": [self.p1], "branch": [self.b1], "position": [self.pos]})

    def seen(self, user, mode=None):
        self.login(user, mode)
        return {(g["number"], r["target_type"]) for g in dist.electronic_page()["groups"] for r in g["rows"]}

    def test_mine_covers_person_branch_department_and_additional_work(self):
        got = self.seen("u_p1")
        self.assertEqual(got, {("MINE", "person"), ("BR", "branch"), ("DEP", "department"), ("POS", "position"),
                               ("MULTI", "person"), ("MULTI", "branch"), ("MULTI", "position")})
        self.assertNotIn("PER", {n for n, _t in got})                                     # زميل في فرعه: ليس له
        self.assertNotIn("OTH", {n for n, _t in got})

    def test_all_mode_shows_everything_to_every_role_without_duplicates(self):
        for user in ("admin", "editor1", "viewer1", "u_p1"):
            got = self.seen(user, "all")
            self.assertEqual({n for n, _t in got}, {"PER", "MINE", "BR", "DEP", "POS", "OTH", "MULTI"}, user)
            page = dist.electronic_page()
            self.assertEqual(page["summary"]["records"], 7)
            self.assertEqual(page["summary"]["total"], 10)                                # كل مستلم مرة واحدة (OTH فيه فرد وفرع)
            keys = [(g["number"], r["target_type"], r["target_id"]) for g in page["groups"] for r in g["rows"]]
            self.assertEqual(len(keys), len(set(keys)), user)

    def test_unrelated_accounts_see_nothing_in_mine(self):
        self.assertEqual(self.seen("editor1"), set())
        self.assertEqual(self.seen("viewer1"), set())
        self.assertEqual(self.seen("admin"), set())                                        # المدير أيضًا: ما يخص حسابه فقط افتراضيًا
        self.assertEqual({n for n, _t in self.seen("u_b2")}, {"OTH"})

    def test_indicators_follow_the_mode(self):
        self.login("u_p1")
        self.assertEqual(dist.electronic_page()["summary"]["total"], 7)
        viewscope.set_mode("all")
        self.assertEqual(dist.electronic_page()["summary"]["total"], 10)

    def test_confirming_is_never_extended_by_all_mode(self):
        self.login("viewer1", "all")
        with self.assertRaises(PermissionDenied):
            dist.confirm_distribution("correspondence", self.r_person, "person", self.p2)
        self.login("u_p1", "all")
        with self.assertRaises(PermissionDenied):
            dist.confirm_distribution("correspondence", self.r_person, "person", self.p2)       # لا نيابة عن زميل
        with self.assertRaises(PermissionDenied):
            dist.open_distribution_attachment("correspondence", self.r_person, dist.record_attachments("correspondence", self.r_person)[0]["id"])

    def test_row_action_flags(self):
        self.login("u_p1", "all")
        rows = {(g["number"], r["target_type"]): r for g in dist.electronic_page()["groups"] for r in g["rows"]}
        self.assertTrue(rows[("MINE", "person")]["mine"])
        self.assertFalse(rows[("PER", "person")]["mine"])
        self.assertFalse(rows[("MINE", "person")]["can_confirm"])                          # لم يفتح المرفق بعد
        self.open_att("correspondence", self.r_mine)
        rows = {(g["number"], r["target_type"]): r for g in dist.electronic_page()["groups"] for r in g["rows"]}
        self.assertTrue(rows[("MINE", "person")]["can_confirm"])
        self.assertFalse(rows[("PER", "person")]["can_confirm"])


class TestFollowCenterAndNotificationsScope(Base3):
    def setUp(self):
        super().setUp()
        recent = clock.now() - timedelta(hours=70)
        self.r_br = sv.save(rec(number="T1", response_required=True, response_immediate=True, received_at=recent), None, ATT, [], "correspondence",
                            tasks={"response": {"branch": [self.b1]}})
        self.r_oth = sv.save(rec(number="T2", response_required=True, response_immediate=True, received_at=recent), None, ATT, [], "correspondence",
                             tasks={"response": {"branch": [self.b2]}})
        with Session() as s, s.begin():
            c = VoyageCategory(name="تدريب"); s.add(c); s.flush(); cat = c.id
        now = clock.now().replace(second=0, microsecond=0)
        mk = lambda name, members: vo.save_voyage({"name": name, "category_id": cat, "topic": "م", "start_at": now - timedelta(days=3),   # noqa: E731
                                                  "end_at": now - timedelta(days=3) + timedelta(hours=4), "member_ids": members})
        self.v_mine, self.v_oth = mk("طلعتي", [self.p1]), mk("طلعة غيري", [self.p3])
        d = clock.now().date()
        comp = sv.lookup_add("company", "ش")
        self.vis_mine = vs.save_visit({"company_id": comp, "subject": "لي", "start_date": d - timedelta(days=3), "end_date": d - timedelta(days=2)}, None, {"branch": [self.b1]})
        self.vis_oth = vs.save_visit({"company_id": comp, "subject": "لغيري", "start_date": d - timedelta(days=3), "end_date": d - timedelta(days=2)}, None, {"branch": [self.b2]})
        self.vis_resp = vs.save_visit({"company_id": comp, "subject": "مسؤولي", "start_date": d - timedelta(days=3), "end_date": d - timedelta(days=2),
                                       "responsible_person_id": self.p1}, None, {"branch": [self.b2]})

    def pending_numbers(self):
        pending, _done = reports.follow_up(reports.Filters())
        return {i["number"] for i in pending}

    def test_follow_up_items_by_mode(self):
        self.login("u_p1")
        self.assertEqual(self.pending_numbers(), {"T1"})
        viewscope.set_mode("all")
        self.assertEqual(self.pending_numbers(), {"T1", "T2"})
        self.login("editor1", "mine")
        self.assertEqual(self.pending_numbers(), set())

    def test_visits_and_voyages_in_follow_center_follow_the_mode(self):
        self.login("u_p1")
        self.assertEqual({v["id"] for v in vs.in_view_scope(vs.list_visits())}, {self.vis_mine, self.vis_resp})      # بالفرع وبالمسؤولية
        self.assertEqual({v["id"] for v in vo.in_view_scope(vo.list_voyages())}, {self.v_mine})
        viewscope.set_mode("all")
        self.assertEqual(len(vs.in_view_scope(vs.list_visits())), 3)
        self.assertEqual(len(vo.in_view_scope(vo.list_voyages())), 2)

    def test_ordinary_pages_are_never_scoped(self):
        for user, mode in (("editor1", "mine"), ("viewer1", "mine"), ("u_p1", "mine"), ("u_p1", "all"), ("admin", "mine")):
            self.login(user, mode)
            self.assertEqual({r.number for r in sv.search("")}, {"T1", "T2"}, (user, mode))
            self.assertEqual({v["id"] for v in vs.list_visits()}, {self.vis_mine, self.vis_oth, self.vis_resp}, (user, mode))   # صفحات الزيارات والطلعات
            self.assertEqual(len(vo.list_voyages()), 2, (user, mode))

    def test_notifications_by_mode(self):
        self.login("u_p1")
        mine = {n["text"] for n in sv.notifications()}
        self.login("u_p1", "all")
        everything = {n["text"] for n in sv.notifications()}
        self.assertTrue(mine < everything)                                               # «ما يخصني» جزء فعلي من «الكل»
        self.login("editor1", "mine")
        self.assertEqual(sv.notifications(), [])
        self.assertEqual(sv.notification_count(), 0)
        viewscope.set_mode("all")
        self.assertGreater(sv.notification_count(), 0)                                    # العدّاد يتبع الاختيار مثل القائمة
        self.assertEqual(sv.notification_count(), len([n for n in sv.notifications() if n["unread"]]))

    def test_no_duplicates_when_related_by_person_branch_and_task(self):
        both = sv.save(rec(number="T3", response_required=True, response_immediate=True, received_at=clock.now() - timedelta(hours=70)), None, ATT, [],
                       "correspondence", targets={"person": [self.p1], "branch": [self.b1]}, tasks={"response": {"branch": [self.b1]}, "present": {"person": [self.p1]}})
        self.login("u_p1")
        pending, _ = reports.follow_up(reports.Filters())
        keys = [(i["number"], i.get("purpose"), i.get("target_type"), i.get("target_id")) for i in pending if i["number"] == "T3"]
        self.assertEqual(len(keys), len(set(keys)))
        titles = [n["text"] for n in sv.notifications() if "T3" in n["text"]]
        self.assertEqual(len(titles), len(set(titles)))
        related = viewscope.related_for_current()
        self.assertIsInstance(related["correspondence"], set)


class TestStandalonePageAndToggle(Base3):
    def setUp(self):
        super().setUp()
        self.rid = sv.save(rec(number="U1", title="موضوع U1"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2]})

    def test_single_toggle_drives_all_pages_and_persists(self):
        from app.ui_dashboard import NotificationsPage, PendingPage
        from app.ui_distribution import ElectronicDistributionsPage
        from app.ui_scope import ScopeToggle
        self.login("viewer1")
        toggle = ScopeToggle()                                                             # الزر الوحيد (في الشريط العلوي للنافذة الرئيسية)
        pages = [PendingPage(), ElectronicDistributionsPage(), NotificationsPage()]
        self.assertEqual(toggle.mode(), "mine")                                            # الافتراضي لحساب جديد
        toggle.bar.buttons["all"].click()
        self.assertEqual(viewscope.get_mode(), "all")                                      # محفوظ
        toggle.bar.buttons["mine"].click()
        self.assertEqual(viewscope.get_mode(), "mine")
        toggle.bar.buttons["all"].click()
        self.assertEqual(ScopeToggle().mode(), "all")                                      # بعد «إعادة فتح البرنامج»
        for p in pages:
            self.assertFalse(hasattr(p, "scope"))                                          # لا أزرار مكررة داخل الصفحات

    def test_changing_mode_refreshes_the_page_content(self):
        from app.ui_distribution import DistributionGroupCard, ElectronicDistributionsPage
        from app.ui_scope import ScopeToggle
        self.login("viewer1")
        toggle = ScopeToggle()
        page = ElectronicDistributionsPage(); page.refresh()
        self.assertEqual(len(page.findChildren(DistributionGroupCard)), 0)
        toggle.bar.buttons["all"].click()
        self.assertEqual(len(page.findChildren(DistributionGroupCard)), 1)
        toggle.bar.buttons["mine"].click()
        self.assertEqual(len(page.findChildren(DistributionGroupCard)), 0)


    def test_page_actions_open_attachment_confirm_and_open_record(self):
        from app.ui_distribution import DistributionGroupCard, ElectronicDistributionsPage
        self.login("u_p1", "all")
        page = ElectronicDistributionsPage(); page.refresh()
        card = page.findChildren(DistributionGroupCard)[0]
        card.toggle.setChecked(True)
        def pick(name):
            for i, r in enumerate(card.rows):
                if r["target_name"].endswith(name):
                    card.table.selectRow(i); return r
        pick("أحمد")
        self.assertTrue(card.btn_open.isEnabled() and card.btn_record.isEnabled() and card.btn_timeline.isEnabled())
        self.assertFalse(card.btn_confirm.isEnabled())                                      # لم يفتح المرفق بعد
        self.assertIn("افتح المرفق", card.btn_confirm.toolTip())
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            card.open_attachment()                                                          # يُسجَّل «فتح المرفق»
        card = [c for c in page.findChildren(DistributionGroupCard)][0]
        card.toggle.setChecked(True); pick("أحمد")
        self.assertTrue(card.btn_confirm.isEnabled())
        with mock.patch("app.ui_distribution.ask", return_value=True), mock.patch("app.ui_distribution.info"):
            card.confirm()
        with Session() as s:
            evs = [(e.event, e.username) for e in s.scalars(select(DistributionEvent).order_by(DistributionEvent.id))]
        self.assertEqual(evs, [("opened", "u_p1"), ("confirmed", "u_p1")])                  # الفتح والتأكيد حدثان منفصلان
        card = [c for c in page.findChildren(DistributionGroupCard)][0]
        card.toggle.setChecked(True)
        pick("بلال")
        self.assertFalse(card.btn_confirm.isEnabled())                                      # زميل: لا تأكيد نيابة عنه
        self.assertIn("نيابة", card.btn_confirm.toolTip())
        with mock.patch("app.ui.open_record_attachments") as plain, mock.patch.object(sv.webbrowser, "open", return_value=True):
            card.open_attachment()                                                          # عرض فقط: فتح عادي بلا تسجيل اطلاع
        self.assertTrue(plain.called)
        with Session() as s:
            self.assertEqual(s.scalar(text("select count(*) from distribution_events")), 2)

    def test_open_record_dialog_is_used(self):
        from app.ui_distribution import DistributionGroupCard, ElectronicDistributionsPage
        self.login("admin", "all")
        page = ElectronicDistributionsPage(); page.refresh()
        card = page.findChildren(DistributionGroupCard)[0]
        card.toggle.setChecked(True); card.table.selectRow(0)
        with mock.patch("app.ui.CorrespondenceDialog") as dlg:
            card.open_record()
        dlg.assert_called_once()
        self.assertEqual(dlg.call_args.args[1:], (self.rid, "correspondence"))

    def test_my_distributions_page_is_gone_but_main_window_works_for_all_roles(self):
        from app import ui
        for user in ("admin", "editor1", "viewer1", "u_p1"):
            self.login(user)
            with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
                win = ui.MainWindow()
            names = [n for n, _p in win.pages]
            self.assertNotIn("توزيعاتي الإلكترونية", names)
            self.assertEqual(names[:3], ["لوحة المعلومات", "مركز المتابعة", "التوزيعات الإلكترونية"])
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
