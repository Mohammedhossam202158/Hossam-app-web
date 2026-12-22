"""المرحلة 7: رقم البند للطلعة (Migration آمن) وفلترته، عدّادات إحصائيات السفينة (ساعات/أميال/عدد) حسب الفلاتر، وإحصائيات الأفراد (دقة الأرقام وعدم التكرار)."""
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


def src(name: str) -> str:
    return (ROOT / "app" / name).read_text(encoding="utf-8")


class TestPhase7Static(unittest.TestCase):
    def test_item_number_end_to_end_wiring(self):
        self.assertGreaterEqual(int(src("migrations.py").split("LATEST = ")[1].split()[0]), 27)
        self.assertIn("ALTER TABLE voyages ADD COLUMN item_number", src("migrations.py"))
        self.assertIn("item_number: Mapped[str]", src("database.py"))
        ui = src("ui_voyages.py")
        for needle in ('("رقم البند", self.item_number)', '"item_number": self.item_number.text()', "item_number"):
            self.assertIn(needle, ui, needle)

    def test_ship_stats_are_three_odometers_without_period_duplicate(self):
        ui = src("ui_voyages.py")
        panel = ui[ui.index("class VoyageStatsPanel"):ui.index("def _days_ar")]
        self.assertIn("OdometerCard(key, title, value, unit, color)", panel)
        for title in ("إجمالي ساعات الإبحار", "إجمالي أميال الإبحار", "عدد طلعات الإبحار"):
            self.assertIn(title, panel)
        self.assertNotIn("self.period", panel)                       # لا فترة ثانية داخل اللوحة: فلاتر الصفحة هي المرجع
        self.assertNotIn("إحصاءات الفترة", panel)

    def test_person_stats_drop_extra_work_column_keep_branch(self):
        ui = src("ui_voyages.py")
        person = ui[ui.index("class PersonStatsPanel"):ui.index("class VoyageStatsTabs")]
        self.assertIn('"الفرع"', person)
        self.assertNotIn('"العمل الإضافي / الاختصاص"', person)

    def test_counter_text_no_scientific_notation(self):
        from importlib import util
        if util.find_spec("PySide6") is None:
            self.skipTest("يحتاج PySide6")
        from app.ui_voyages import counter_text
        self.assertEqual(counter_text(1234567), "1,234,567")
        self.assertEqual(counter_text(1234.5), "1,234.5")
        self.assertEqual(counter_text(0), "0")


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestVoyageStats(Base3):
    def setUp(self):
        super().setUp()
        scopehelper.see_all(self)
        self.login("admin")
        self.b = sv.lookup_add("branch", "فرع س")
        self.b2v = sv.lookup_add("branch", "فرع ص")
        self.p1 = sv.lookup_add("person", "زيد", self.b, rank="رائد", crew_category="officer", in_both=True)
        self.p2 = sv.lookup_add("person", "عمر", self.b2v, rank="نقيب", crew_category="officer", in_both=True)
        with Session() as s, s.begin():
            c1 = VoyageCategory(name="تدريب"); c2 = VoyageCategory(name="عمليات"); s.add_all([c1, c2]); s.flush()
            self.c1, self.c2 = c1.id, c2.id
        now = clock.now().replace(second=0, microsecond=0)
        mk = lambda name, cat, days, h, m, mem, item="": vo.save_voyage({   # noqa: E731
            "name": name, "category_id": cat, "item_number": item, "topic": "م", "start_at": now - timedelta(days=days),
            "end_at": now - timedelta(days=days) + timedelta(hours=4), "sea_hours": h, "nautical_miles": m, "member_ids": mem})
        self.v1 = mk("أ", self.c1, 10, "5", "20", [self.p1, self.p2], "ب-7")
        self.v2 = mk("ب", self.c2, 6, "3", "12", [self.p1], "ب-9")
        self.v3 = mk("ج", self.c1, 3, "", "", [self.p1])

    def test_item_number_saved_searchable_and_kept_on_old_style_edit(self):
        row = vo.get_voyage(self.v1)
        self.assertEqual(row["item_number"], "ب-7")
        self.assertEqual([r["id"] for r in vo.list_voyages("ب-9")], [self.v2])                  # البحث برقم البند
        vo.save_voyage({"name": "أ", "category_id": self.c1, "topic": "م", "start_at": row["start_at"], "end_at": row["end_at"],
                        "sea_hours": "5", "nautical_miles": "20"}, self.v1)                       # استدعاء قديم بلا المفتاح: لا يمحو الرقم
        self.assertEqual(vo.get_voyage(self.v1)["item_number"], "ب-7")

    def test_category_filter_drives_counters(self):
        rows = vo.list_voyages("", self.c1)
        st = vo.statistics("all", voyage_ids={r["id"] for r in rows})["lifetime"]
        self.assertEqual((st["count"], st["hours"], st["miles"]), (2, 5.0, 20.0))               # الناقص لا يُحسب صفرًا ولا يُحذف من العدد
        self.assertEqual(st["missing_hours"], 1)
        other = vo.statistics("all", voyage_ids={self.v2})["lifetime"]
        self.assertEqual((other["count"], other["hours"], other["miles"]), (1, 3.0, 12.0))

    def test_person_stats_unique_correct_and_follow_filters(self):
        ps = vo.person_statistics("all", include_upcoming=True)["persons"]
        ids = [e["person_id"] for e in ps]
        self.assertEqual(len(ids), len(set(ids)))                                                # لا تكرار أشخاص
        zayd = next(e for e in ps if e["person_id"] == self.p1)
        self.assertEqual((zayd["count"], zayd["hours"], zayd["miles"], zayd["missing_hours"]), (3, 8.0, 32.0, 1))
        only = vo.person_statistics("all", include_upcoming=True, voyage_ids={self.v2})["persons"]
        self.assertEqual([(e["person_id"], e["count"], e["hours"]) for e in only], [(self.p1, 1, 3.0)])
        branch = vo.person_statistics("all", include_upcoming=True, branch_id=self.b2v)["persons"]
        self.assertEqual([e["person_id"] for e in branch], [self.p2])

    def test_stats_panel_shows_three_odometers(self):
        from app.ui_voyages import OdometerCard, VoyagesPage
        page = VoyagesPage(); page.refresh()
        page.tabs.setCurrentIndex(1)
        cards = page.stats.ship.findChildren(OdometerCard)
        self.assertEqual({c.key for c in cards}, {"voyage_hours", "voyage_miles", "voyage_total"})
        self.assertEqual({c.key: c.value_text for c in cards}["voyage_total"], "3")


if __name__ == "__main__":
    unittest.main()
