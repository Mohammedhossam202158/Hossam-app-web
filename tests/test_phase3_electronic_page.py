"""المرحلة 3 (الخطة الجديدة): صفحة «التوزيعات الإلكترونية» المستقلة — الرؤية بحسب الدور والنطاق، الحالات الخمس، الفلاتر،
المؤشرات والنسب، السجل الزمني للمساءلة، وعدم اعتبار فتح المرفق تأكيدًا.
الجزء الأول نقي (بلا قاعدة بيانات)، والثاني على قاعدة حقيقية مؤقتة (يحتاج SQLAlchemy)."""
import os
import re
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(ROOT))

from app import dist_rules  # noqa: E402


def row(state, late=False):
    return {"state": state, "late": late, "overdue_by": timedelta(hours=1) if late else None}


class TestPageRulesPure(unittest.TestCase):
    def test_cancelled_is_the_fifth_state_and_excluded_from_active_filters(self):
        c = row(dist_rules.CANCELLED)
        self.assertTrue(dist_rules.page_matches("cancelled", c))
        self.assertTrue(dist_rules.page_matches("all", c))
        for key in ("active", "", "pending", "new", "opened", "confirmed", "late"):
            self.assertFalse(dist_rules.page_matches(key, c), key)

    def test_filters_separate_new_opened_confirmed_and_late(self):
        new, opened, done, late = row("new"), row("opened"), row("confirmed"), row("opened", True)
        self.assertEqual([dist_rules.page_matches("new", r) for r in (new, opened, done, late)], [True, False, False, False])
        self.assertEqual([dist_rules.page_matches("opened", r) for r in (new, opened, done, late)], [False, True, False, True])
        self.assertEqual([dist_rules.page_matches("confirmed", r) for r in (new, opened, done, late)], [False, False, True, False])
        self.assertEqual([dist_rules.page_matches("late", r) for r in (new, opened, done, late)], [False, False, False, True])
        self.assertEqual([dist_rules.page_matches("active", r) for r in (new, opened, done, late)], [True] * 4)

    def test_group_stats_do_not_count_cancelled_and_open_is_not_confirm(self):
        rows = [row("confirmed"), row("opened"), row("opened", True), row("new"), row(dist_rules.CANCELLED)]
        st = dist_rules.group_stats(rows)
        self.assertEqual((st["total"], st["confirmed"], st["opened"], st["new"], st["late"], st["cancelled"], st["rate"]), (4, 1, 2, 1, 1, 1, 25))

    def test_empty_stats(self):
        self.assertEqual(dist_rules.group_stats([])["rate"], 0)

    def test_sort_rows_accepts_a_generator(self):
        rows = [dict(row("new"), distributed_at=datetime(2026, 1, 1)), dict(row("confirmed"), distributed_at=None, confirmed_at=datetime(2026, 1, 2))]
        self.assertEqual(len(dist_rules.sort_rows(r for r in rows)), 2)


class TestStaticPlacement(unittest.TestCase):
    ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
    dash = (ROOT / "app" / "ui_dashboard.py").read_text(encoding="utf-8")

    def test_sidebar_order_and_visibility_for_every_role(self):
        m = re.search(r"self\.pages = \[(.*?)\]\n", self.ui, re.S)
        names = re.findall(r'\("([^"]+)", self\.\w+\)', m.group(1))
        self.assertEqual(names[:3], ["لوحة المعلومات", "مركز المتابعة", "التوزيعات الإلكترونية"])
        before = self.ui[:self.ui.index('("التوزيعات الإلكترونية", self.distributions_page)')]
        self.assertNotIn("security.can(", before.rsplit("self.pages = [", 1)[1])      # الصفحة غير مشروطة بصلاحية: مدير ومحرر ومشاهد

    def test_not_a_sub_page_of_the_follow_up_center(self):
        # الخطة النهائية 3.3/3.4: قسم «التوزيعات الإلكترونية» باقٍ في مركز المتابعة، وهو نفس مكوّن الصفحة المستقلة (لا نسخة مكررة)
        self.assertNotIn("dist_bar", self.dash)
        self.assertIn('("dist", "📬  التوزيعات الإلكترونية")', self.dash)
        self.assertIn("ElectronicDistributionsPage(embedded=True", self.dash)
        self.assertNotIn("seen_late", self.dash)

    def test_my_distributions_page_is_removed_from_the_program(self):
        """الخطة النهائية 3.3: صفحة «توزيعاتي الإلكترونية» المستقلة أُزيلت (واجهة الوصول فقط)، والخدمات والبيانات باقية."""
        self.assertNotIn("InboxPage", self.ui)
        self.assertNotIn("توزيعاتي", self.ui)
        self.assertNotIn("class InboxPage", (ROOT / "app" / "ui_distribution.py").read_text(encoding="utf-8"))
        self.assertIn("def my_distributions", (ROOT / "app" / "distribution.py").read_text(encoding="utf-8"))


try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text  # noqa: E402

    from app import clock, distribution as dist, security, services as sv  # noqa: E402
    from app.database import Base, DistributionEvent, RecordTargetLog, Session  # noqa: E402
    from app.security import AppError, PermissionDenied  # noqa: E402

ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]
PW = "secret123"


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestElectronicPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
            s.execute(text("DELETE FROM users WHERE username <> 'admin'"))
        users = Base.metadata.tables["users"]
        with Session() as s:
            has_admin = s.scalars(select(users.c.id).where(users.c.username == "admin")).first() is not None
        if not has_admin:
            sv.create_first_admin("admin", "المدير", PW)
        self.as_user("admin")
        self.b1, self.b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
        self.p1, self.p2 = (sv.lookup_add("person", n, self.b1, in_both=True) for n in ("أحمد", "بلال"))
        self.p3 = sv.lookup_add("person", "كمال", self.b2, in_both=True)
        self.pos = sv.lookup_add("position", "رئيس الشعبة")
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        sv.create_user("u_p2", "حساب بلال", PW, "viewer", person_id=self.p2)
        sv.create_user("u_p3", "حساب كمال", PW, "viewer", person_id=self.p3)
        sv.create_user("ed_b1", "محرر الفرع", PW, "editor", branch_id=self.b1)
        sv.create_user("ed_free", "محرر بلا ربط", PW, "editor")
        sv.create_user("watcher", "مشاهد", PW, "viewer")
        self.r1 = sv.save(rec(number="F1", title="خطة التدريب"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2]})
        self.s1 = sv.save(rec(number="S1", title="إشارة الصيانة"), None, ATT, [], "signal", targets={"branch": [self.b1]})
        self.r2 = sv.save(rec(number="F2", title="كتاب آخر"), None, ATT, [], "correspondence", targets={"person": [self.p3], "position": [self.pos]})
        self.as_user("admin")

    def as_user(self, username):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if username == "admin":                              # المدير يرى الكل بالاختيار «عرض جميع البيانات» (الافتراضي: ما يخص حسابه فقط)
            from app import viewscope
            viewscope.set_mode("all")

    def act(self, username, kind, rid, target, confirm):
        self.as_user(username)
        att_id = dist.record_attachments(kind, rid)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment(kind, rid, att_id)
        if confirm:
            dist.confirm_distribution(kind, rid, *target)

    def edit(self, number, title, rid, targets):
        self.as_user("admin")
        sv.save(rec(number=number, title=title), rid, [], [], "correspondence", targets=targets)

    def rows(self, **f):
        d = dist.electronic_page(f or None)
        return {(g["kind"], g["number"]): g for g in d["groups"]}, d

    # ---- الرؤية بحسب الدور والنطاق (في الخلفية)
    def test_admin_sees_everything_grouped_by_record(self):
        groups, data = self.rows()
        self.assertEqual({k[1] for k in groups}, {"F1", "S1", "F2"})
        self.assertEqual(len(groups[("correspondence", "F1")]["rows"]), 2)
        self.assertEqual(data["summary"]["total"], 5)
        self.assertEqual(data["summary"]["records"], 3)
        self.assertEqual({g["kind"] for g in groups.values()}, {"correspondence", "signal"})

    def test_every_role_can_open_the_page_and_scope_is_enforced(self):
        expected = {"u_p1": {("correspondence", "F1", "person", self.p1)},
                    "u_p2": {("correspondence", "F1", "person", self.p2)},
                    "u_p3": {("correspondence", "F2", "person", self.p3)},
                    "ed_b1": {("signal", "S1", "branch", self.b1)},        # فرعه لا أفراده
                    "ed_free": set(), "watcher": set()}
        for user, want in expected.items():
            self.as_user(user)
            data = dist.electronic_page()
            got = {(g["kind"], g["number"], r["target_type"], r["target_id"]) for g in data["groups"] for r in g["rows"]}
            self.assertEqual(got, want, user)
            self.assertEqual(data["summary"]["total"], len(want), user)           # المؤشرات ضمن النطاق أيضًا
            self.assertEqual(data["counts"]["all"], len(want), user)

    def test_scope_also_applies_to_cancelled_rows_and_timeline(self):
        self.edit("F1", "خطة التدريب", self.r1, {"person": [self.p1]})   # أُزيل بلال
        self.as_user("u_p1")
        self.assertEqual({r["target_id"] for g in dist.electronic_page({"status": "all"})["groups"] for r in g["rows"]}, {self.p1})
        with self.assertRaises(PermissionDenied):
            dist.target_timeline("correspondence", self.r1, "person", self.p2)
        self.as_user("watcher")
        with self.assertRaises(PermissionDenied):
            dist.target_timeline("correspondence", self.r1, "person", self.p1)
        self.as_user("admin")
        self.assertTrue(dist.target_timeline("correspondence", self.r1, "person", self.p2))

    def test_unknown_status_or_kind_is_rejected(self):
        with self.assertRaises(AppError):
            dist.electronic_page({"status": "غير موجودة"})
        with self.assertRaises(AppError):
            dist.electronic_page({"kind": "xx"})

    # ---- الحالات الخمس
    def test_five_states(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)        # تم التأكيد
        self.act("u_p2", "correspondence", self.r1, ("person", self.p2), confirm=False)       # فُتح ولم يُؤكَّد
        self.edit("F2", "كتاب آخر", self.r2, {"person": [self.p3]})   # أُزيل العمل الإضافي
        self.as_user("admin")
        later = clock.now() + timedelta(days=30)                                              # مهما طال الانتظار لا «تأخر»: المتابعة بلا مهلة
        data = dist.electronic_page({"status": "all"}, now=later)
        by = {(g["number"], r["target_type"], r["target_id"]): r for g in data["groups"] for r in g["rows"]}
        self.assertEqual(by[("F1", "person", self.p1)]["state"], "confirmed")
        self.assertEqual(by[("F1", "person", self.p2)]["state"], "opened")
        self.assertFalse(by[("F1", "person", self.p2)]["late"])                                 # لا مهلة ولا تأخر
        self.assertEqual(by[("F1", "person", self.p2)]["state_label"], "تم فتح المرفق ولم يتم تأكيد الاطلاع")
        self.assertEqual(by[("F1", "person", self.p2)]["waiting_for"] > timedelta(days=29), True)       # ما زال ينتظر التأكيد
        self.assertEqual(by[("S1", "branch", self.b1)]["state"], "new")
        self.assertEqual(by[("F2", "position", self.pos)]["state"], dist_rules.CANCELLED)       # أُلغيت مع بقاء السجل
        self.assertFalse(by[("F2", "position", self.pos)]["late"])
        self.assertEqual(by[("F2", "position", self.pos)]["cancelled_by"], "admin")
        self.assertIsNotNone(by[("F2", "position", self.pos)]["cancelled_at"])

    def test_opening_the_attachment_is_never_a_confirmation(self):
        self.act("u_p2", "correspondence", self.r1, ("person", self.p2), confirm=False)
        self.as_user("admin")
        groups, data = self.rows()
        r = next(r for r in groups[("correspondence", "F1")]["rows"] if r["target_id"] == self.p2)
        self.assertEqual(r["state"], "opened")
        self.assertIsNone(r["confirmed_at"])
        self.assertEqual(r["confirmed_by"], "")
        self.assertEqual(data["summary"]["confirmed"], 0)
        self.assertEqual(data["summary"]["opened"], 1)
        self.assertEqual(data["summary"]["rate"], 0)

    def test_cancelled_keeps_events_and_does_not_enter_the_rate(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        self.edit("F1", "خطة التدريب", self.r1, {"person": [self.p2]})   # أُزيل أحمد بعد تأكيده
        self.as_user("admin")
        groups, data = self.rows(status="all")
        g = groups[("correspondence", "F1")]
        cancelled = next(r for r in g["rows"] if r["state"] == dist_rules.CANCELLED)
        self.assertEqual((cancelled["target_id"], cancelled["confirmed_by"], cancelled["confirmed_account"]), (self.p1, "أحمد", "u_p1"))
        self.assertEqual(g["stats"]["total"], 1)                                                # بلال فقط
        self.assertEqual(g["stats"]["cancelled"], 1)
        self.assertEqual(g["stats"]["rate"], 0)
        with Session() as s:
            self.assertEqual(s.scalars(select(DistributionEvent).where(DistributionEvent.event == "confirmed")).all().__len__(), 1)  # لم يُفقد

    # ---- الفلاتر
    def test_filters(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        self.act("u_p2", "correspondence", self.r1, ("person", self.p2), confirm=False)
        self.as_user("admin")
        keys = lambda **f: {k[1] for k in self.rows(**f)[0]}                                   # noqa: E731
        self.assertEqual(keys(kind="signal"), {"S1"})
        self.assertEqual(keys(kind="correspondence"), {"F1", "F2"})
        self.assertEqual(keys(number="S1"), {"S1"})
        self.assertEqual(keys(text="التدريب"), {"F1"})
        self.assertEqual(keys(branch_id=self.b1), {"F1", "S1"})
        self.assertEqual(keys(branch_id=self.b2), {"F2"})
        self.assertEqual(keys(person_id=self.p3), {"F2"})
        self.assertEqual(keys(position_id=self.pos), {"F2"})
        self.assertEqual(keys(department_id=999), set())
        self.assertEqual(keys(status="confirmed"), {"F1"})
        self.assertEqual(keys(status="opened"), {"F1"})
        self.assertEqual(keys(status="new"), {"S1", "F2"})
        today = clock.now().date()
        self.assertEqual(keys(date_from=today, date_to=today), {"F1", "S1", "F2"})
        self.assertEqual(keys(date_from=today + timedelta(days=1)), set())
        self.assertEqual(keys(date_to=today - timedelta(days=1)), set())
        self.assertEqual({g["number"] for g in dist.electronic_page({"status": "pending"})["groups"]}, {"S1", "F2", "F1"})      # يحتاج تأكيدًا فورًا
        with self.assertRaises(AppError):
            dist.electronic_page({"status": "late"})                                                                     # لا حالة «متأخر» بعد الآن

    def test_status_filter_shows_only_matching_rows_but_stats_cover_the_record(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        self.as_user("admin")
        g = self.rows(status="new")[0][("correspondence", "F1")]
        self.assertEqual([r["target_id"] for r in g["rows"]], [self.p2])
        self.assertEqual((g["stats"]["confirmed"], g["stats"]["total"], g["stats"]["rate"]), (1, 2, 50))

    def test_counts_and_summary_indicators(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        self.act("u_p2", "correspondence", self.r1, ("person", self.p2), confirm=False)
        self.as_user("admin")
        data = dist.electronic_page()
        sm = data["summary"]
        self.assertEqual((sm["total"], sm["confirmed"], sm["opened"], sm["new"], sm["pending"], sm["rate"]), (5, 1, 1, 3, 4, 20))
        self.assertEqual((data["counts"]["confirmed"], data["counts"]["opened"], data["counts"]["new"], data["counts"]["all"]), (1, 1, 3, 5))
        self.assertEqual(data["counts"]["cancelled"], 0)

    def test_paper_and_deleted_records_do_not_appear(self):
        from app.database import RecordTarget
        paper = sv.save(rec(number="PAPER"), None, ATT, [], "correspondence")
        with Session() as s, s.begin():
            s.add(RecordTarget(kind="correspondence", record_id=paper, target_type="person", target_id=self.p1, electronic=False))
        sv.soft_delete(self.r1, "correspondence")
        self.assertEqual({k[1] for k in self.rows(status="all")[0]}, {"S1", "F2"})

    # ---- السجل الزمني للمساءلة
    def test_timeline_has_add_open_confirm_with_account_and_real_person(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        self.as_user("admin")
        tl = dist.target_timeline("correspondence", self.r1, "person", self.p1)
        self.assertEqual([e["event"] for e in tl], ["added", "opened", "confirmed"])
        conf = tl[-1]
        self.assertEqual((conf["account"], conf["actor"]), ("u_p1", "أحمد"))                   # الحساب والشخص الفعلي
        self.assertEqual(tl[0]["account"], "admin")                                             # من أضافه
        self.assertTrue(all(e["at"] for e in tl))
        self.assertEqual([e["at"] for e in tl], sorted(e["at"] for e in tl))

    def test_timeline_includes_modification_and_re_add(self):
        self.edit("F1", "خطة التدريب", self.r1, {"person": [self.p2]})
        self.edit("F1", "خطة التدريب", self.r1, {"person": [self.p1, self.p2]})
        tl = dist.target_timeline("correspondence", self.r1, "person", self.p1)
        self.assertEqual([e["event"] for e in tl], ["added", "removed", "added"])
        self.assertEqual(tl[1]["account"], "admin")

    def test_history_cannot_be_edited_or_deleted_through_the_session(self):
        self.act("u_p1", "correspondence", self.r1, ("person", self.p1), confirm=True)
        with Session() as s:
            ev = s.scalars(select(DistributionEvent)).first()
            ev.actor_name = "تزوير"
            with self.assertRaises(Exception):
                s.commit()
        with Session() as s:
            lg = s.scalars(select(RecordTargetLog)).first()
            with self.assertRaises(Exception):
                s.delete(lg); s.commit()

    def test_no_history_is_lost_when_recipients_change(self):
        self.act("u_p2", "correspondence", self.r1, ("person", self.p2), confirm=False)
        for targets in ({"person": [self.p1]}, {"person": [self.p1, self.p2]}):
            self.edit("F1", "خطة التدريب", self.r1, targets)
        self.as_user("admin")
        kinds = [e["event"] for e in dist.target_timeline("correspondence", self.r1, "person", self.p2)]
        self.assertEqual(kinds, ["added", "opened", "removed", "added"])

    def test_export_uses_existing_service_and_viewer_cannot_export(self):
        self.as_user("u_p1")
        with self.assertRaises(PermissionDenied):
            dist.export_follow_up("all")
        self.as_user("admin")
        self.assertTrue(dist.export_follow_up("all").exists())

    def test_query_count_does_not_grow_with_records(self):
        from sqlalchemy import event as sa_event
        from app.database import engine
        counter = {"n": 0}
        sa_event.listen(engine, "before_cursor_execute", lambda *a, **k: counter.__setitem__("n", counter["n"] + 1))
        self.as_user("admin")
        dist.electronic_page(); first = counter["n"]
        for i in range(6):
            sv.save(rec(number=f"X{i}"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2]})
        counter["n"] = 0
        dist.electronic_page()
        self.assertLessEqual(counter["n"], first + 2)


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestPageWidget(unittest.TestCase):
    def setUp(self):
        from tests import scopehelper
        scopehelper.no_modal(self)

    """الواجهة في وضع بلا شاشة: الصفحة تُبنى لكل دور وتعرض البطاقات والمستلمين والسجل الزمني."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:                                                           # pragma: no cover
            raise unittest.SkipTest("يحتاج PySide6")
        cls.app = QApplication.instance() or QApplication([])
        sv.init_app()

    def test_page_builds_for_each_role_with_scope(self):
        helper = TestElectronicPage("test_admin_sees_everything_grouped_by_record")
        helper.setUp()
        from app.ui_distribution import DistributionGroupCard, ElectronicDistributionsPage, TimelineDialog
        for user, n_groups in (("admin", 3), ("ed_b1", 1), ("u_p1", 1), ("watcher", 0)):
            helper.as_user(user)
            page = ElectronicDistributionsPage()
            page.refresh()
            cards = page.findChildren(DistributionGroupCard)
            self.assertEqual(len(cards), n_groups, user)
        helper.as_user("admin")
        page = ElectronicDistributionsPage(); page.refresh()
        card = page.findChildren(DistributionGroupCard)[0]
        card.toggle.setChecked(True)
        self.assertEqual(card.table.rowCount(), len(card.group["rows"]))
        card.table.selectRow(0)
        with mock.patch.object(TimelineDialog, "exec", return_value=0) as ex:
            card.show_timeline()
        self.assertTrue(ex.called)
        page.refresh()                                                                  # التحديث يبقي المفتوح مفتوحًا
        reopened = [c for c in page.findChildren(DistributionGroupCard) if c.key == card.key][0]
        self.assertTrue(reopened.toggle.isChecked())
        page.bar.set_value("pending")
        self.assertEqual(page.filters()["status"], "pending")

    def test_main_window_shows_the_page_third_for_admin_editor_and_viewer(self):
        helper = TestElectronicPage("test_admin_sees_everything_grouped_by_record")
        helper.setUp()
        from app import ui
        for user in ("admin", "ed_b1", "u_p1", "watcher"):
            helper.as_user(user)
            with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
                win = ui.MainWindow()                                                   # بلا نسخ احتياطية يومية تُفسد اختبارات النسخ في نفس المجلد
            names = [n for n, _p in win.pages]
            self.assertEqual(names[:3], ["لوحة المعلومات", "مركز المتابعة", "التوزيعات الإلكترونية"], user)
            self.assertNotIn("توزيعاتي", names, user)
            win.sidebar.setCurrentRow(2)                                               # فتح الصفحة يحدّثها دون أخطاء
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
