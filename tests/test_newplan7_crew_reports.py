"""المرحلة 7 (الخطة الجديدة): إحصائيات الأفراد وتقارير الطاقم (Word / PDF) من البيانات الفعلية، وصحة الحسابات ومطابقة التقارير للقاعدة."""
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

from app import crew_report  # noqa: E402

try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text

    from app import clock, services as sv, voyages as vo
    from app.database import AuditLog, Base, Session, VoyageCategory
    from app.security import AppError, PermissionDenied

PW = "secret123"


class TestPureHtml(unittest.TestCase):
    DATA = {"kind": "top_hours", "title": "تقرير <تجريبي>", "meta": {"generated_at": __import__("datetime").datetime(2026, 12, 1, 10, 0), "by": "م", "filters": "ف"},
            "sections": [{"heading": "قسم", "columns": ["أ", "ب"], "rows": [["1", "رائد أحمد & آخرون"]], "note": "ملاحظة"},
                         {"heading": "فارغ", "columns": ["أ"], "rows": [], "note": ""}]}

    def test_html_is_rtl_escaped_and_complete(self):
        html = crew_report.build_html(self.DATA)
        self.assertIn("dir='rtl'", html)
        self.assertIn("&lt;تجريبي&gt;", html)
        self.assertIn("رائد أحمد &amp; آخرون", html)
        self.assertIn("لا توجد بيانات مسجلة", html)
        self.assertIn("ملاحظة", html)

    def test_word_variant_has_word_headers(self):
        html = crew_report.build_html(self.DATA, word=True)
        self.assertIn("WordSection1", html)
        self.assertIn("urn:schemas-microsoft-com:office:word", html)

    def test_number_helpers(self):
        self.assertEqual(crew_report._num(None), "غير مسجل")
        self.assertEqual(crew_report._num(8.0), "8")
        self.assertEqual(crew_report._num(2.5), "2.5")


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class Base7(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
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
        sv.create_user("viewer1", "مشاهد", PW, "viewer")
        self.b1, self.b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
        self.o1 = sv.lookup_add("person", "أحمد", self.b1, rank="رائد", crew_category="officer", in_both=True)
        self.o2 = sv.lookup_add("person", "بلال", self.b2, rank="نقيب", crew_category="officer", in_both=True)
        self.e1 = sv.lookup_add("person", "كمال", self.b1, rank="رقيب", crew_category="enlisted", in_both=True)
        self.x1 = sv.lookup_add("person", "نبيل", crew_category="other", in_both=True)
        with Session() as s, s.begin():
            c = VoyageCategory(name="تدريب"); s.add(c); s.flush(); self.cat = c.id
        now = clock.now().replace(second=0, microsecond=0)

        def v(name, days, hours, miles):
            start = now - timedelta(days=days)
            return vo.save_voyage({"name": name, "category_id": self.cat, "topic": "موضوع " + name, "start_at": start,
                                   "end_at": start + timedelta(hours=6), "sea_hours": hours, "nautical_miles": miles})
        self.v1, self.v2, self.v3 = v("طلعة 1", 40, "10", "50"), v("طلعة 2", 20, "4.5", "30"), v("طلعة 3", 5, "", "")      # الأخيرة بلا ساعات/أميال
        self.up = vo.save_voyage({"name": "قادمة", "category_id": self.cat, "topic": "م", "start_at": now + timedelta(days=5),
                                  "end_at": now + timedelta(days=5, hours=3), "sea_hours": "3", "nautical_miles": "9"})
        vo.set_members(self.v1, [self.o1, self.o2, self.e1])
        vo.set_members(self.v2, [self.o1, self.e1])
        vo.set_members(self.v3, [self.o1])
        vo.set_members(self.up, [self.o2])

    def as_user(self, username):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if username == "admin":                              # المدير يرى الكل بالاختيار «عرض جميع البيانات» (الافتراضي: ما يخص حسابه فقط)
            from app import viewscope
            viewscope.set_mode("all")

    def section_rows(self, data, i=0):
        return data["sections"][i]["rows"]


class TestStatisticsAndTopReports(Base7):
    def test_person_numbers_match_hand_calculation(self):
        by = {e["person_id"]: e for e in vo.person_statistics(include_zero=True)["persons"]}
        self.assertEqual((by[self.o1]["count"], by[self.o1]["hours"], by[self.o1]["miles"]), (3, 14.5, 80.0))
        self.assertEqual(by[self.o1]["missing_hours"], 1)                       # طلعة 3 بلا ساعات: لا تُحتسب صفرًا
        self.assertEqual((by[self.e1]["count"], by[self.e1]["hours"], by[self.e1]["miles"]), (2, 14.5, 80.0))
        self.assertEqual((by[self.o2]["count"], by[self.o2]["hours"]), (1, 10.0))   # القادمة لا تُحتسب افتراضيًا
        self.assertEqual(by[self.x1]["count"], 0)
        self.assertEqual([v["name"] for v in by[self.o1]["voyages"]], ["طلعة 3", "طلعة 2", "طلعة 1"])      # أسماء الطلعات الأحدث أولًا

    def test_three_rankings(self):
        names = lambda kind: [r[1] for r in crew_report.collect(kind)["sections"][0]["rows"]]               # noqa: E731
        self.assertEqual(names("top_voyages")[0], "رائد / أحمد")
        self.assertEqual(names("top_voyages")[1:], ["رقيب / كمال", "نقيب / بلال"])
        self.assertEqual(names("top_hours")[:2], ["رائد / أحمد", "رقيب / كمال"])                               # 14.5 ثم 14.5 (الأكثر طلعات أولًا)
        self.assertEqual(names("top_hours")[2], "نقيب / بلال")
        self.assertEqual(names("top_miles")[0], "رائد / أحمد")

    def test_top_report_rows_match_statistics_exactly(self):
        st = vo.person_statistics(sort_by="hours")["persons"]
        rows = crew_report.collect("top_hours")["sections"][0]["rows"]
        self.assertEqual(len(rows), len(st))
        for row, e in zip(rows, st):
            self.assertEqual((row[1], row[4], row[5], row[6]), (e["label"], str(e["count"]), f"{e['hours']:g}", f"{e['miles']:g}"))
        self.assertIn("دون تقسيم", crew_report.collect("top_hours")["sections"][0]["note"])

    def test_unrecorded_values_say_not_recorded(self):
        solo = sv.lookup_add("person", "منفرد", crew_category="enlisted", in_both=True)
        vo.set_members(self.v3, [self.o1, solo])
        rows = {r[1]: r for r in crew_report.collect("top_voyages")["sections"][0]["rows"]}
        self.assertEqual(rows["منفرد"][5:], ["غير مسجل", "غير مسجل"])
        self.assertNotIn("منفرد", [r[1] for r in crew_report.collect("top_voyages", include_upcoming=False)["sections"][0]["rows"] if r[4] == "0"])

    def test_period_and_branch_filters(self):
        today = clock.now().date()
        rows = crew_report.collect("top_voyages", "custom", today - timedelta(days=25), today)["sections"][0]["rows"]
        self.assertEqual({r[1]: r[4] for r in rows}, {"رائد / أحمد": "2", "رقيب / كمال": "1"})
        rows = crew_report.collect("top_voyages", branch_id=self.b2)["sections"][0]["rows"]
        self.assertEqual([r[1] for r in rows], ["نقيب / بلال"])
        self.assertIn("الفترة", crew_report.collect("top_voyages")["meta"]["filters"])


class TestDetailAndTotals(Base7):
    def test_person_report(self):
        d = crew_report.collect("person", person_id=self.o1)
        info = dict(self.section_rows(d, 0))
        self.assertEqual((info["الرتبة والاسم"], info["التصنيف"], info["الفرع"], info["عدد الطلعات"]), ("رائد / أحمد", "الضباط", "فرع 1", "3"))
        self.assertEqual((info["إجمالي ساعات الإبحار"], info["إجمالي الأميال البحرية"]), ("14.5", "80"))
        rows = self.section_rows(d, 1)
        self.assertEqual([r[1] for r in rows], ["طلعة 3", "طلعة 2", "طلعة 1"])
        self.assertEqual(rows[0][5:7], ["غير مسجل", "غير مسجل"])
        self.assertEqual(rows[1][5:7], ["4.5", "30"])
        self.assertIn("رائد / أحمد", d["title"])

    def test_person_report_requires_valid_person(self):
        with self.assertRaises(AppError):
            crew_report.collect("person")
        with self.assertRaises(AppError):
            crew_report.collect("person", person_id=99999)
        d = crew_report.collect("person", person_id=self.x1)                        # فرد بلا طلعات: تقرير بدون جدول طلعات
        self.assertEqual(self.section_rows(d, 1), [])

    def test_voyage_report_uses_registered_members_not_old_attachment(self):
        d = crew_report.collect("voyage", voyage_id=self.v1)
        info = dict(self.section_rows(d, 0))
        self.assertEqual((info["عدد الضباط"], info["عدد الأفراد"], info["عدد الدرجات الأخرى"], info["إجمالي المشاركين"]), ("2", "1", "0", "3"))
        self.assertEqual((info["ساعات الإبحار"], info["الأميال البحرية"], info["البند"]), ("10", "50", "تدريب"))
        self.assertEqual([r[1] for r in self.section_rows(d, 1)], ["رائد / أحمد", "نقيب / بلال", "رقيب / كمال"])
        vo.set_members(self.v1, [])
        self.assertEqual(self.section_rows(crew_report.collect("voyage", voyage_id=self.v1), 1), [])          # من القاعدة لا من المرفق
        with self.assertRaises(AppError):
            crew_report.collect("voyage")

    def test_totals_report(self):
        d = crew_report.collect("totals")
        ship = dict(self.section_rows(d, 0))
        self.assertEqual(ship["عدد الطلعات"], "3")                                                    # بلا القادمة
        self.assertEqual((ship["إجمالي ساعات الإبحار (الطلعات المسجلة)"], ship["إجمالي الأميال البحرية (الطلعات المسجلة)"]), ("14.5", "80"))
        self.assertEqual((ship["طلعات بلا ساعات مسجلة"], ship["طلعات بلا أميال مسجلة"]), ("1", "1"))
        cats = {r[0]: r for r in self.section_rows(d, 1)}
        self.assertEqual(cats["الضباط"][1:], ["2", "2", "4"])                                         # أحمد 3 + بلال 1
        self.assertEqual(cats["الأفراد"][1:], ["1", "1", "2"])
        self.assertEqual(cats["الدرجات الأخرى"][1:], ["1", "0", "0"])
        self.assertEqual(cats["الإجمالي"][1:], ["4", "3", "6"])
        everyone = {r[1]: r for r in self.section_rows(d, 2)}                                  # القسم الثالث: كل المشاركين وإحصائياتهم
        self.assertEqual(len(everyone), 4)
        self.assertEqual(everyone["رائد / أحمد"][4:], ["3", "14.5", "80"])
        self.assertEqual(everyone["نبيل"][4], "0")
        self.assertEqual(d["title"], "تقرير شامل للمشاركين وإحصائياتهم")

    def test_unknown_kind(self):
        with self.assertRaises(AppError):
            crew_report.collect("zzz")


class TestExports(Base7):
    def test_word_export_matches_data_and_is_audited(self):
        d = crew_report.collect("person", person_id=self.o1)
        path = crew_report.export_word(d)
        self.assertTrue(path.exists() and path.suffix == ".doc")
        html = path.read_text(encoding="utf-8-sig")
        for needle in ("dir='rtl'", "رائد / أحمد", "طلعة 2", "غير مسجل", "WordSection1", "14.5"):
            self.assertIn(needle, html)
        with Session() as s:
            self.assertTrue(any(a.action == "export" and a.entity == "crew_report_word" and path.name in a.details for a in s.scalars(select(AuditLog))))

    def test_pdf_export_is_a_real_pdf_with_arabic(self):
        d = crew_report.collect("top_voyages")
        path = crew_report.export_pdf(d)
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 2000)
        self.assertEqual(path.suffix, ".pdf")

    def test_viewer_cannot_export_but_empty_is_rejected(self):
        d = crew_report.collect("top_voyages")
        self.as_user("viewer1")
        with self.assertRaises(PermissionDenied):
            crew_report.export_word(d)
        with self.assertRaises(PermissionDenied):
            crew_report.export_pdf(d)
        self.as_user("admin")
        empty = crew_report.collect("top_voyages", branch_id=999)
        with self.assertRaises(AppError):
            crew_report.export_word(empty)
        with self.assertRaises(AppError):
            crew_report.export_pdf(empty)

    def test_all_six_types_export_to_both_formats(self):
        args = {"person": {"person_id": self.o1}, "voyage": {"voyage_id": self.v2}}
        for kind in crew_report.TYPES:
            d = crew_report.collect(kind, **args.get(kind, {}))
            self.assertTrue(crew_report.export_word(d).exists(), kind)
            self.assertTrue(crew_report.export_pdf(d).exists(), kind)

    def test_old_crew_attachments_untouched_by_reports(self):
        before = vo.get_voyage(self.v1)["crew_list_link"]
        crew_report.export_word(crew_report.collect("voyage", voyage_id=self.v1))
        self.assertEqual(vo.get_voyage(self.v1)["crew_list_link"], before)


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestPanel(Base7):
    def test_panel_report_controls_and_export(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from app.ui_voyages import PersonStatsPanel
        panel = PersonStatsPanel()
        panel.refresh()
        self.assertEqual([panel.report_type.itemData(i) for i in range(panel.report_type.count())], list(crew_report.TYPES))
        self.assertTrue(panel.report_person.isHidden() and panel.report_voyage.isHidden())
        panel.report_type.setCurrentIndex(panel.report_type.findData("person"))
        self.assertFalse(panel.report_person.isHidden())
        panel.report_person.setCurrentIndex(panel.report_person.findData(self.o1))
        self.assertEqual(panel.report_data()["sections"][0]["rows"][0], ["الرتبة والاسم", "رائد / أحمد"])
        with mock.patch("app.ui_voyages.info") as shown:
            panel.export_report("word"); panel.export_report("pdf")
        self.assertEqual(shown.call_count, 2)
        panel.report_type.setCurrentIndex(panel.report_type.findData("voyage"))
        self.assertFalse(panel.report_voyage.isHidden())
        panel.report_voyage.setCurrentIndex(panel.report_voyage.findData(self.v1))
        self.assertEqual(panel.report_data()["kind"], "voyage")
        panel.sort.setCurrentIndex(panel.sort.findData("hours"))                    # ترتيب الأفراد بالساعات في الجدول نفسه
        panel.refresh()
        self.assertEqual(panel.table.item(0, 1).text(), "رائد / أحمد")


if __name__ == "__main__":
    unittest.main()
