"""مركز المتابعة الموحّد: التوزيعات الإلكترونية التي تحتاج تأكيد اطلاع (فور الإضافة، بلا مهلة)، الردود المتأخرة، مع بقاء الزيارات والطلعات
وتبويباتها، وظهور كل نوع في «الكل» وفي تبويبه المنفصل مع سبب ظهوره. قسم التوزيعات هو نفس مكوّن الصفحة المستقلة."""
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(tempfile.mkdtemp(prefix="corr_test_")) / "data"))

try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text

    from app import clock, distribution as dist, reports, services as sv, visits as vs, voyages as vo, workflow
    from app.database import Base, Session, VoyageCategory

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
class Base6(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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
        self.b1 = sv.lookup_add("branch", "فرع 1")
        self.p1 = sv.lookup_add("person", "أحمد", self.b1, rank="رائد", in_both=True)
        self.p2 = sv.lookup_add("person", "بلال", self.b1, in_both=True)
        self.p3 = sv.lookup_add("person", "كمال", in_both=True)
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        sv.create_user("u_p2", "حساب بلال", PW, "viewer", person_id=self.p2)
        self.rid = sv.save(rec(number="F1"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2, self.p3]})
        self.sid = sv.save(rec(number="S1"), None, ATT, [], "signal", targets={"person": [self.p3]})
        self.late = clock.now() + timedelta(days=dist.due_days() + 3)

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
        self.as_user("admin")


class TestPendingFollowupService(Base6):
    """التوزيعات الإلكترونية في المتابعة: فور الإضافة، بلا مهلة، وكل مستلم من وقته."""

    def test_appears_immediately_without_waiting(self):
        rows = dist.pending_followup()                                                          # الآن بلا أي تقديم للساعة
        self.assertEqual(len(rows), 4)                                                          # 3 مستلمين في F1 + 1 في S1
        self.assertTrue(all(not r["late"] and r["due_at"] is None for r in rows))

    def test_items_have_type_reason_and_longest_waiting_first(self):
        self.act("u_p2", "correspondence", self.rid, ("person", self.p2), confirm=False)       # فتح بلا تأكيد
        rows = dist.pending_followup(self.late)
        by = {(r["number"], r["target_id"]): r for r in rows}
        self.assertEqual(by[("F1", self.p1)]["reason_key"], "never_opened")
        self.assertEqual(by[("F1", self.p2)]["reason_key"], "opened_unconfirmed")
        self.assertIn("فتح المرفق ليس تأكيدًا", by[("F1", self.p2)]["reason"])
        self.assertEqual((by[("S1", self.p3)]["kind_label"], by[("F1", self.p1)]["kind_label"]), ("إشارة", "مكاتبة"))
        waits = [r["waiting_for"] for r in rows]
        self.assertEqual(waits, sorted(waits, reverse=True))

    def test_opening_is_not_completion_but_confirming_is_and_updates_automatically(self):
        self.act("u_p1", "correspondence", self.rid, ("person", self.p1), confirm=False)
        self.assertIn(self.p1, {r["target_id"] for r in dist.pending_followup()})              # فُتح فقط: يبقى في المتابعة
        self.act("u_p1", "correspondence", self.rid, ("person", self.p1), confirm=True)
        self.assertNotIn(self.p1, {r["target_id"] for r in dist.pending_followup()})           # تأكّد: يختفي تلقائيًا

    def test_removed_recipient_and_deleted_record_leave_followup(self):
        sv.save(rec(number="F1"), self.rid, [], [], "correspondence", targets={"person": [self.p1]})
        self.assertEqual({(r["number"], r["target_id"]) for r in dist.pending_followup()}, {("F1", self.p1), ("S1", self.p3)})
        sv.soft_delete(self.sid, "signal")
        self.assertEqual({r["number"] for r in dist.pending_followup()}, {"F1"})

    def test_default_scope_for_non_admin_is_only_his_own(self):
        self.as_user("u_p1")
        self.assertEqual({(r["number"], r["target_id"]) for r in dist.pending_followup()}, {("F1", self.p1)})

    def test_new_recipient_starts_from_its_own_time_and_editing_does_not_reset(self):
        from app.database import RecordTarget
        def stamps():
            with Session() as s:
                return {(t.target_type, t.target_id): t.electronic_at for t in s.scalars(select(RecordTarget).where(
                    RecordTarget.kind == "correspondence", RecordTarget.record_id == self.rid, RecordTarget.electronic.is_(True)))}
        before = stamps()
        import time; time.sleep(0.01)
        extra = sv.lookup_add("person", "نبيل", in_both=True)
        sv.save(rec(number="F1", title="عنوان معدّل تمامًا"), self.rid, [], [], "correspondence",
                targets={"person": [self.p1, self.p2, self.p3, extra]})                              # تعديل البيانات + إضافة مستلم
        after = stamps()
        for key, value in before.items():
            self.assertEqual(after[key], value, key)                                                  # لا إعادة ضبط للسابقين
        self.assertGreater(after[("person", extra)], max(before.values()))                           # الجديد من وقت إضافته


class TestFollowCenterUI(Base6):
    def setUp(self):
        super().setUp()
        from PySide6.QtWidgets import QApplication
        from tests import scopehelper
        scopehelper.no_modal(self)
        self.app = QApplication.instance() or QApplication([])
        # رد متأخر: مكاتبة وارد تحتاج ردًا فوريًا منذ يومين، مسندة لفرع
        self.reply = sv.save(rec(number="R9", response_required=True, response_immediate=True, received_at=clock.now() - timedelta(hours=60)),
                             None, ATT, [], "correspondence", tasks={"response": {"branch": [self.b1]}})
        with Session() as s, s.begin():
            cat = VoyageCategory(name="تدريب"); s.add(cat); s.flush(); self.cat = cat.id
        now = clock.now().replace(second=0, microsecond=0)
        self.voy = vo.save_voyage({"name": "طلعة", "category_id": self.cat, "topic": "م", "start_at": now - timedelta(days=3),
                                   "end_at": now - timedelta(days=3) + timedelta(hours=4)})       # انتهت وناقصة الساعات والأميال والتقرير
        d = clock.now().date()
        self.visit = vs.save_visit({"company_id": sv.lookup_add("company", "ش"), "subject": "فحص", "start_date": d - timedelta(days=3),
                                    "end_date": d - timedelta(days=2), "is_general": True}, None, {})

    def page(self):
        from app.ui_dashboard import PendingPage
        page = PendingPage()
        page.refresh()
        return page

    def test_segments_include_all_followup_types_and_keep_old_ones(self):
        page = self.page()
        for key in ("all", "response", "late_reply", "present", "unassigned", "dist", "visits", "voyages", "done"):
            self.assertIn(key, page.segments.buttons)
        self.assertNotIn("seen_late", page.segments.buttons)

    def test_late_reply_tab(self):
        page = self.page()
        page.segments.set_value("late_reply")
        self.assertEqual(page.segments.buttons["late_reply"].text().count("1"), 1)
        numbers = {i["number"] for i in page.items if page._bucket(i) == "response" and i["state"] == workflow.OVERDUE}
        self.assertEqual(numbers, {"R9"})
        self.assertIn("1 سجل", page.summary.text())

    def test_dist_section_is_the_very_same_component_as_the_standalone_page(self):
        from app.ui_distribution import ElectronicDistributionsPage
        page = self.page()
        self.assertIsInstance(page.dist_view, ElectronicDistributionsPage)
        self.assertTrue(page.dist_view.isHidden())
        page.segments.set_value("dist")
        self.assertFalse(page.dist_view.isHidden())
        self.assertTrue(page.scroll.isHidden() and page.summary.isHidden())
        self.assertEqual(page.dist_view.bar.value(), "pending")                                    # يعرض ما يحتاج تأكيدًا
        from app.ui_distribution import DistributionGroupCard
        self.assertEqual(len(page.dist_view.findChildren(DistributionGroupCard)), 2)             # F1 و S1
        page.segments.set_value("response")
        self.assertTrue(page.dist_view.isHidden())
        self.assertFalse(page.scroll.isHidden())

    def test_all_tab_counts_and_dist_cards(self):
        from PySide6.QtWidgets import QLabel
        self.act("u_p2", "correspondence", self.rid, ("person", self.p2), confirm=False)
        page = self.page()
        total = len(dist.group_followup(dist.pending_followup()))          # سجلان (F1 بثلاثة مستلمين، S1) لا أربعة بنود
        self.assertEqual(total, 2)
        self.assertIn("2", page.segments.buttons["dist"].text())
        base = len({(i["kind"], i["record_id"]) for i in page.items})
        self.assertEqual(page.segments.buttons["all"].text().count(str(base + 1 + 1 + total)), 1)
        page.segments.set_value("all")
        self.assertIn(f"{total} سجل توزيع إلكتروني يحتاج تأكيد اطلاع", page.summary.text())

    def test_distribution_card_in_all_tab_shows_type_recipient_and_reason(self):
        from PySide6.QtWidgets import QLabel
        page = self.page()
        row = next(g for g in dist.group_followup(dist.pending_followup()) if g["number"] == "S1")
        card = page._dist_card(row)
        texts = " | ".join(l.text() for l in card.findChildren(QLabel))
        for needle in ("إشارة", "رقم S1", "كمال", "سبب الظهور", "لم يُفتح المرفق", "بانتظار التأكيد"):
            self.assertIn(needle, texts)
        self.assertNotIn("متأخر", texts.replace("بانتظار التأكيد", ""))                              # لا مفهوم تأخر ولا مهلة

    def test_card_button_emits_navigation_signal(self):
        from PySide6.QtWidgets import QPushButton
        page = self.page()
        row = next(g for g in dist.group_followup(dist.pending_followup()) if g["number"] == "S1")
        got = []
        page.open_distribution.connect(lambda k, n: got.append((k, n)))
        card = page._dist_card(row)
        btn = [b for b in card.findChildren(QPushButton) if "التوزيعات الإلكترونية" in b.text()][0]
        btn.click()
        self.assertEqual(got, [("signal", "S1")])

    def test_completion_updates_followup_status_automatically(self):
        page = self.page()
        self.assertEqual(len(dist.pending_followup()), 4)
        self.act("u_p1", "correspondence", self.rid, ("person", self.p1), confirm=True)
        self.act("u_p2", "correspondence", self.rid, ("person", self.p2), confirm=True)
        page.refresh()
        self.assertEqual(len(dist.pending_followup()), 2)                                       # بقي كمال في F1 وفرع/كمال في S1
        self.assertEqual(len(dist.group_followup(dist.pending_followup())), 2)                  # F1 ما زال ظاهرًا لأن كمال لم يؤكد
        self.as_user("admin")
        sv.save(rec(number="F1"), self.rid, [], [], "correspondence", targets={"person": [self.p1, self.p2]})       # إزالة كمال
        page.refresh()
        self.assertEqual(len(dist.group_followup(dist.pending_followup())), 1)                  # بقي S1 فقط
        self.assertIn("1", page.segments.buttons["dist"].text())

    def test_old_follow_center_items_still_work(self):
        page = self.page()
        page.segments.set_value("visits")
        self.assertIn("1", page.segments.buttons["visits"].text())
        page.segments.set_value("voyages")
        self.assertIn("1", page.segments.buttons["voyages"].text())
        page.segments.set_value("response")
        self.assertTrue(any(i["number"] == "R9" for i in page.items))

    def test_main_window_navigates_to_the_record_in_distributions_page(self):
        from app import ui
        with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
            win = ui.MainWindow()
        win.open_distribution_view("correspondence", "F1")
        names = [n for n, _p in win.pages]
        self.assertEqual(names[win.sidebar.currentRow()], "التوزيعات الإلكترونية")
        flt = win.distributions_page.filters()
        self.assertEqual((flt["kind"], flt["number"]), ("correspondence", "F1"))
        self.assertIn("التوزيعات الإلكترونية", names)
        win.deleteLater()

    def test_export_dist_tab_uses_existing_export(self):
        page = self.page()
        page.segments.set_value("dist")
        with mock.patch("app.ui_distribution.info") as shown, mock.patch.object(dist, "export_follow_up", return_value="x.xlsx") as ex:
            page.export()
        ex.assert_called_once()
        self.assertTrue(shown.called)




@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestNoDuplicateItems(Base6):
    def test_record_linked_by_person_branch_and_position_appears_once(self):
        pos = sv.lookup_add("position", "رئيس الشعبة")
        sv.set_position_holders(pos, [self.p1])
        rid = sv.save(rec(number="M1"), None, ATT, [], "correspondence", targets={"person": [self.p1], "branch": [self.b1], "position": [pos]})
        sv.create_user("multi", "متعدد", PW, "viewer", person_id=self.p1, branch_id=self.b1)
        self.as_user("multi")
        rows = [r for r in dist.pending_followup() if r["number"] == "M1"]
        self.assertEqual(len(rows), 3)                                                          # ثلاثة مستلمين مرتبطين بحسابه
        groups = [g for g in dist.group_followup(dist.pending_followup()) if g["number"] == "M1"]
        self.assertEqual(len(groups), 1)                                                        # لكن السجل مرة واحدة في المتابعة
        self.assertEqual(len(groups[0]["recipients"]), 3)
        self.assertIn("لم يُفتح المرفق", groups[0]["reason"])


if __name__ == "__main__":
    unittest.main()
