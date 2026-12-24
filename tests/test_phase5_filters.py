"""المرحلة 5 (الخطة الجديدة): فلاتر الزيارات وطلعات الإبحار بتجربة مركز المتابعة (زر فتح/إغلاق، بطاقة مطوية، مكوّن مُعاد الاستعمال)،
وعملها مع البحث والتصنيفات وحالات المتابعة دون إلغاء أي فلتر قائم."""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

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

    from app import clock, services as sv, visits as vs, voyages as vo
    from app.database import Base, Session, VoyageCategory

PW = "secret123"
ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]


def rec(ctype, number):
    return {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
            "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None, "is_copy": False,
            "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
            "confidentiality": "عادية", "employee": "", "notes": ""}


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class Base5F(unittest.TestCase):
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
        ok, _ = sv.authenticate("admin", PW)
        self.assertTrue(ok)
        self.today = clock.now().date()


class TestVisitFilters(Base5F):
    def setUp(self):
        super().setUp()
        self.c1, self.c2 = sv.lookup_add("company", "شركة الأمل"), sv.lookup_add("company", "شركة النور")
        self.b1, self.b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
        self.p1 = sv.lookup_add("person", "أحمد", rank="رائد", in_both=True)
        types = {t.name: t.id for t in sv.lookup_list("visit_type", False)}
        self.t1 = next(iter(types.values())) if types else None
        d = self.today
        self.v_a = vs.save_visit({"company_id": self.c1, "subject": "إصلاح مولد", "start_date": d, "end_date": d,
                                  "visit_type_id": self.t1, "responsible_person_id": self.p1}, None, {"branch": [self.b1]})
        self.v_b = vs.save_visit({"company_id": self.c2, "subject": "فحص كاميرات", "start_date": d + timedelta(days=10),
                                  "end_date": d + timedelta(days=12)}, None, {"branch": [self.b2]})
        self.v_c = vs.save_visit({"company_id": self.c1, "subject": "زيارة عامة للمكان", "start_date": d - timedelta(days=20),
                                  "end_date": d - timedelta(days=18), "is_general": True}, None, {})
        rid = sv.save(rec("صادر", "O1"), None, ATT, [], "correspondence")
        vs.link_record(self.v_c, "correspondence", rid, vs.ROLE_REPORT)               # تقرير نجاح لزيارة (ج)

    def ids(self, **f):
        return {v["id"] for v in vs.filter_visits(vs.list_visits(f.pop("text", "")), **f)}

    def test_no_filters_returns_everything(self):
        self.assertEqual(self.ids(), {self.v_a, self.v_b, self.v_c})

    def test_each_filter(self):
        self.assertEqual(self.ids(company_id=self.c1), {self.v_a, self.v_c})
        self.assertEqual(self.ids(company_id=self.c2), {self.v_b})
        self.assertEqual(self.ids(responsible_id=self.p1), {self.v_a})
        self.assertEqual(self.ids(branch_id=self.b1), {self.v_a})
        self.assertEqual(self.ids(branch_id=self.b2), {self.v_b})
        self.assertEqual(self.ids(scope="general"), {self.v_c})
        self.assertEqual(self.ids(scope="specific"), {self.v_a, self.v_b})
        self.assertEqual(self.ids(report="with"), {self.v_c})
        self.assertEqual(self.ids(report="without"), {self.v_a, self.v_b})
        if self.t1:
            self.assertEqual(self.ids(visit_type_id=self.t1), {self.v_a})

    def test_department_filter_and_person_matches_responsible_or_target(self):
        dept = sv.lookup_add("department", "قسم 1", self.b1)
        p2 = sv.lookup_add("person", "بلال", self.b2, in_both=True)
        d = self.today
        v_dep = vs.save_visit({"company_id": self.c2, "subject": "قسم", "start_date": d, "end_date": d}, None, {"department": [dept], "person": [p2]})
        self.assertEqual(self.ids(department_id=dept), {v_dep})
        self.assertEqual(self.ids(responsible_id=p2), {v_dep})                           # الشخص المستهدف لا المسؤول فقط
        self.assertEqual(self.ids(responsible_id=self.p1), {self.v_a})                   # والمسؤول
        self.assertEqual(self.ids(department_id=dept, company_id=self.c1), set())

    def test_date_range_uses_overlap(self):
        d = self.today
        self.assertEqual(self.ids(date_from=d, date_to=d), {self.v_a})
        self.assertEqual(self.ids(date_from=d + timedelta(days=11), date_to=d + timedelta(days=30)), {self.v_b})      # تتقاطع آخر يوم
        self.assertEqual(self.ids(date_to=d - timedelta(days=19)), {self.v_c})                                         # تتقاطع جزئيًا
        self.assertEqual(self.ids(date_from=d + timedelta(days=40)), set())

    def test_filters_combine_with_search_and_states(self):
        self.assertEqual(self.ids(text="مولد", company_id=self.c1), {self.v_a})
        self.assertEqual(self.ids(text="مولد", company_id=self.c2), set())
        self.assertEqual(self.ids(text="الأمل", report="without"), {self.v_a})
        rows = vs.filter_visits(vs.list_visits(""), company_id=self.c1)
        keys = {v["id"]: v["state"]["key"] for v in rows}
        self.assertEqual(keys[self.v_c], vs.COMPLETED)                                  # حالات المتابعة تبقى صحيحة بعد التصفية
        self.assertEqual({v["id"] for v in rows if vs.needs_followup(v)}, {self.v_a})

    def test_filter_does_not_mutate_or_hide_records_of_visits(self):
        v = vs.filter_visits(vs.list_visits(""), company_id=self.c1)
        self.assertEqual(len(next(x for x in v if x["id"] == self.v_c)["records"]), 1)


class TestVoyageFilters(Base5F):
    def setUp(self):
        super().setUp()
        with Session() as s, s.begin():
            c1, c2 = VoyageCategory(name="تدريب"), VoyageCategory(name="دورية")
            s.add_all([c1, c2]); s.flush()
            self.c1, self.c2 = c1.id, c2.id
        self.p1 = sv.lookup_add("person", "أحمد", rank="رائد", crew_category="officer", in_both=True)
        self.p2 = sv.lookup_add("person", "كمال", rank="رقيب", crew_category="enlisted", in_both=True)
        now = clock.now().replace(second=0, microsecond=0)

        def v(name, cat, days, hours="5", miles="20"):
            start = now - timedelta(days=days)
            return vo.save_voyage({"name": name, "category_id": cat, "topic": "موضوع " + name, "start_at": start,
                                   "end_at": start + timedelta(hours=6), "sea_hours": hours, "nautical_miles": miles})
        self.va, self.vb, self.vc = v("طلعة أ", self.c1, 30), v("طلعة ب", self.c2, 10, hours="", miles=""), v("طلعة ج", self.c1, 2)
        vo.set_members(self.va, [self.p1, self.p2]); vo.set_members(self.vb, [self.p2])
        rid = sv.save(rec("صادر", "R1"), None, ATT, [], "correspondence")
        vo.set_success_report(self.va, rid)

    def rows(self, text="", category=None, d_from=None, d_to=None):
        return vo.list_voyages(text, category, None, d_from, d_to, with_links=True)

    def ids(self, rows=None, **f):
        return {r["id"] for r in vo.filter_voyages(rows if rows is not None else self.rows(), **f)}

    def test_no_filters_returns_everything(self):
        self.assertEqual(self.ids(), {self.va, self.vb, self.vc})

    def test_each_filter(self):
        self.assertEqual(self.ids(person_id=self.p1), {self.va})
        self.assertEqual(self.ids(person_id=self.p2), {self.va, self.vb})
        self.assertEqual(self.ids(report="with"), {self.va})
        self.assertEqual(self.ids(report="without"), {self.vb, self.vc})
        self.assertEqual(self.ids(crew="with"), {self.va, self.vb})
        self.assertEqual(self.ids(crew="without"), {self.vc})
        self.assertEqual(self.ids(data="complete"), {self.va, self.vc})
        self.assertEqual(self.ids(data="missing"), {self.vb})

    def test_combines_with_existing_category_dates_search_and_states(self):
        now = clock.now().date()
        self.assertEqual(self.ids(self.rows(category=self.c1), person_id=self.p2), {self.va})
        self.assertEqual(self.ids(self.rows(d_from=now - timedelta(days=15)), crew="with"), {self.vb})
        self.assertEqual(self.ids(self.rows(text="طلعة ج"), report="without"), {self.vc})
        self.assertEqual(self.ids(self.rows(text="طلعة ج"), report="with"), set())
        states = {r["id"]: r["state"]["key"] for r in vo.filter_voyages(self.rows(), data="missing")}
        self.assertEqual(states[self.vb], vo.NEEDS_COMPLETION)                          # الحالة المحسوبة سليمة بعد التصفية

    def test_inactive_member_filter_still_finds_voyage(self):
        sv.lookup_set_active("person", self.p1, False)
        self.assertEqual(self.ids(person_id=self.p1), {self.va})


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestPagesUI(Base5F):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:                                                       # pragma: no cover
            raise unittest.SkipTest("يحتاج PySide6")
        cls.app = QApplication.instance() or QApplication([])
        super().setUpClass()

    def test_filter_bar_is_the_shared_component_with_toggle_like_follow_up_center(self):
        from app.ui import FilterBar
        from app.ui_visits import VisitsPage
        from app.ui_voyages import VoyagesPage
        for page in (VisitsPage(), VoyagesPage()):
            self.assertIsInstance(page.filter_bar, FilterBar)
            self.assertTrue(page.filter_bar.button.isCheckable())
            self.assertTrue(page.filter_bar.card.isHidden())                            # مطوية افتراضيًا
            page.filter_bar.button.click()
            self.assertFalse(page.filter_bar.card.isHidden())                           # فتح
            page.filter_bar.button.click()
            self.assertTrue(page.filter_bar.card.isHidden())                            # إغلاق
        src = (ROOT / "app" / "ui_dashboard.py").read_text(encoding="utf-8")
        self.assertIn('make_button("🔎  فلاتر"', src)                                    # نفس نص الزر في مركز المتابعة

    def test_visits_page_filters_search_and_counts(self):
        from app.ui_visits import VisitsPage
        c1, c2 = sv.lookup_add("company", "شركة 1"), sv.lookup_add("company", "شركة 2")
        d = self.today
        vs.save_visit({"company_id": c1, "subject": "مولد", "start_date": d, "end_date": d, "is_general": True}, None, {})
        vs.save_visit({"company_id": c2, "subject": "كاميرا", "start_date": d + timedelta(days=9), "end_date": d + timedelta(days=9), "is_general": True}, None, {})
        from app import viewscope
        viewscope.set_mode("all")                                                         # الصفحات تخضع لنطاق العرض (الافتراضي «ما يخص حسابي»)
        page = VisitsPage(); page.refresh()
        self.assertEqual(page.segments.buttons["all"].text().count("2"), 1)
        page.f_company.setCurrentIndex(page.f_company.findData(c1))
        self.assertEqual(len(page.visits), 1)
        self.assertIn("(1)", page.filter_bar.button.text())                              # عداد الفلاتر الفعّالة
        page.search_box.setText("كاميرا"); page._search_timer.stop(); page._reset()
        self.assertEqual(len(page.visits), 0)                                            # بحث + فلتر معًا
        page.clear_filters()
        page.search_box.setText(""); page._reset()
        self.assertEqual(len(page.visits), 2)
        self.assertEqual(page.filter_bar.button.text(), "🔎  فلاتر")
        page.f_company.setCurrentIndex(page.f_company.findData(c1))
        page.show_segment("all")                                                         # القفز من اللوحة يمسح الفلاتر
        self.assertEqual(len(page.visits), 2)

    def test_voyages_page_filters_keep_old_category_and_dates_controls(self):
        from app.ui_voyages import VoyagesPage
        with Session() as s, s.begin():
            c = VoyageCategory(name="تدريب"); s.add(c); s.flush(); cat = c.id
        p1 = sv.lookup_add("person", "أحمد", rank="رائد", in_both=True)
        now = clock.now().replace(second=0, microsecond=0)
        a = vo.save_voyage({"name": "أ", "category_id": cat, "topic": "م", "start_at": now - timedelta(days=3), "end_at": now - timedelta(days=3) + timedelta(hours=5),
                            "sea_hours": "5", "nautical_miles": "10", "member_ids": [p1]})
        b = vo.save_voyage({"name": "ب", "category_id": cat, "topic": "م", "start_at": now - timedelta(days=2), "end_at": now - timedelta(days=2) + timedelta(hours=5),
                            "sea_hours": "5", "nautical_miles": "10"})
        from app import viewscope
        viewscope.set_mode("all")                                                         # الصفحات تخضع لنطاق العرض (الافتراضي «ما يخص حسابي»)
        page = VoyagesPage(); page.refresh()
        self.assertEqual({v["id"] for v in page.voyages}, {a, b})
        page.person.setCurrentIndex(page.person.findData(p1))
        self.assertEqual({v["id"] for v in page.voyages}, {a})
        self.assertIn("(1)", page.filter_bar.button.text())
        page.category.setCurrentIndex(page.category.findData(cat))                       # فلتر البند القديم ما زال يعمل
        self.assertEqual({v["id"] for v in page.voyages}, {a})
        page.crew.setCurrentIndex(page.crew.findData("without"))
        self.assertEqual(page.voyages, [])
        page.clear_filters()
        self.assertEqual({v["id"] for v in page.voyages}, {a, b})
        page.person.setCurrentIndex(page.person.findData(p1)); page.show_target("all")
        self.assertEqual({v["id"] for v in page.voyages}, {a, b})


if __name__ == "__main__":
    unittest.main()
