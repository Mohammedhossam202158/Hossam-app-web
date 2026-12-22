"""المرحلة 7: كروت الطلعات (ملخص أعداد الطاقم بلا أسماء)، عدّادات النتائج المفلترة، وتبسيط الإحصائيات."""
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel
    from tests.test_final3_view_scope import Base3
    from tests import scopehelper
    from app import clock, services as sv, voyages as vo
    from app.database import Session, VoyageCategory
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestVoyageCards(Base3):
    def setUp(self):
        super().setUp()
        scopehelper.see_all(self)
        self.login("admin")
        self.b = sv.lookup_add("branch", "فرع س")
        mk = lambda n, r, c: sv.lookup_add("person", n, self.b, rank=r, crew_category=c, in_both=True)   # noqa: E731
        self.o1, self.o2 = mk("زيد", "رائد", "officer"), mk("عمر", "نقيب", "officer")
        self.e1, self.e2, self.e3 = mk("ياسر", "رقيب", "enlisted"), mk("وليد", "جندي", "enlisted"), mk("طارق", "جندي", "enlisted")
        self.x1 = mk("ليلى", "", "other")
        with Session() as s, s.begin():
            c = VoyageCategory(name="تدريب"); s.add(c); s.flush(); self.cat = c.id
            c2 = VoyageCategory(name="عمليات"); s.add(c2); s.flush(); self.cat2 = c2.id
        now = clock.now().replace(second=0, microsecond=0)
        mkv = lambda name, cat, days, h, m, mem: vo.save_voyage({   # noqa: E731
            "name": name, "category_id": cat, "topic": "م", "start_at": now - timedelta(days=days),
            "end_at": now - timedelta(days=days) + timedelta(hours=4), "sea_hours": h, "nautical_miles": m, "member_ids": mem})
        self.v1 = mkv("الأولى", self.cat, 10, "5", "20", [self.o1, self.o2, self.e1, self.e2, self.e3, self.x1])
        self.v2 = mkv("الثانية", self.cat2, 6, "3", "12", [self.o1])
        self.v3 = mkv("الثالثة", self.cat, 3, "", "", [])

    def page(self):
        from app.ui_voyages import VoyagesPage
        page = VoyagesPage(); page.refresh()
        return page

    def texts(self, w):
        return " | ".join(l.text() for l in w.findChildren(QLabel))

    def test_card_shows_counts_not_names(self):
        page = self.page()
        card = page.card(next(v for v in page.voyages if v["id"] == self.v1))
        t = self.texts(card)
        self.assertIn("ضباط: 2 — أفراد: 3 — درجات أخرى: 1 — الإجمالي: 6", t)
        for name in ("زيد", "عمر", "ياسر", "وليد", "طارق", "ليلى", "آخرين"):
            self.assertNotIn(name, t, name)

    def test_names_still_in_details(self):
        from app.ui_voyages import VoyageDetailsDialog
        dlg = VoyageDetailsDialog(None, self.v1)
        self.assertIn("زيد", self.texts(dlg))

    def test_counts_are_computed_from_current_classification(self):
        sv.lookup_update("person", self.e1, "ياسر", crew_category="officer")
        page = self.page()
        card = page.card(next(v for v in page.voyages if v["id"] == self.v1))
        self.assertIn("ضباط: 3 — أفراد: 2", self.texts(card))

    def test_totals_follow_filters(self):
        page = self.page()
        self.assertIn("3 طلعة", page.summary.text())
        self.assertIn("ساعات الإبحار: 8", page.summary.text())          # 5 + 3 (الثالثة بلا بيانات لا تُحسب صفرًا)
        self.assertIn("الأميال البحرية: 32", page.summary.text())
        self.assertIn("1 بلا ساعات", page.summary.text())
        page.category.setCurrentIndex(page.category.findData(self.cat2))
        self.assertIn("1 طلعة", page.summary.text())
        self.assertIn("ساعات الإبحار: 3", page.summary.text())
        self.assertNotIn("⚠", page.summary.text())
        page.person.setCurrentIndex(page.person.findData(self.x1))      # فرد لم يشارك إلا في الأولى، والبند يستبعدها
        self.assertEqual(page.summary.text(), "")
        page.clear_filters()
        self.assertIn("3 طلعة", page.summary.text())

    def test_totals_follow_state_tab(self):
        page = self.page()
        page.segments.set_value(vo.NEEDS_COMPLETION, emit=True)       # الثلاث تحتاج استكمالًا (بلا تقرير نجاح/كشف)
        self.assertIn("3 طلعة", page.summary.text())
        page.segments.set_value(vo.COMPLETED, emit=True)
        self.assertEqual(page.summary.text(), "")

    def test_stats_panel_has_no_monthly_charts(self):
        from app.ui_voyages import VoyageStatsPanel
        panel = VoyageStatsPanel(); panel.refresh()
        t = self.texts(panel)
        self.assertNotIn("شهريًا", t)
        self.assertIn("توزيع الطلعات حسب البند", t)
        self.assertIn("إجمالي ساعات الإبحار", t)
        self.assertIn("monthly", vo.statistics("all"))                   # الخدمة كما هي (الاختبارات القديمة)

    def test_stats_follow_page_filters(self):
        self.assertEqual(vo.statistics("all", voyage_ids={self.v2})["lifetime"]["count"], 1)
        self.assertEqual(vo.statistics("all", voyage_ids=set())["lifetime"]["count"], 0)
        self.assertEqual(vo.statistics("all")["lifetime"]["count"], 3)
        ps = vo.person_statistics("all", voyage_ids={self.v2}, include_upcoming=True)["persons"]
        self.assertEqual([p["person_id"] if "person_id" in p else p.get("id") for p in ps], [self.o1])
        page = self.page()
        page.tabs.setCurrentIndex(1)                                  # تبويب الإحصاءات: نفس البحث والفلاتر ظاهرة فوق التبويبات
        self.assertFalse(page.filter_bar.card.isHidden() and page.filter_bar.button is None)
        page.category.setCurrentIndex(page.category.findData(self.cat2))
        t = self.texts(page.stats.ship)
        self.assertIn("إحصائيات النتائج المفلترة", t)
        self.assertEqual(page.stats.ship.ids_provider(), {self.v2})
        self.assertEqual(page.stats.ship.findChildren(QLabel)[0].text() is not None, True)


if __name__ == "__main__":
    unittest.main()
