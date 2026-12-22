"""المرحلة 3: إحصائيات السفينة والأفراد على قاعدة حقيقية مؤقتة (تفاصيل الطلعات، الفترة، الترتيب، التصدير، الصلاحيات).
تحتاج: pip install -r requirements.txt   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import security, services as sv, voyages as vo  # noqa: E402
from app.database import Base, Session  # noqa: E402
from app.security import AppError, CurrentUser, PermissionDenied  # noqa: E402

NOW = datetime(2026, 6, 20, 12, 0)


def login(role="admin"):
    security.login(CurrentUser(1, role, role, role))


class TestVoyageStatistics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        cat = sv.lookup_add("voyage_category", "تدريب")
        self.b1, self.b2 = sv.lookup_add("branch", "فرع أ"), sv.lookup_add("branch", "فرع ب")
        self.p1 = sv.lookup_add("person", "أحمد", self.b1, None, "رائد", "ملاحة", in_both=True)
        self.p2 = sv.lookup_add("person", "بلال", self.b2, None, "نقيب", in_both=True)
        self.p3 = sv.lookup_add("person", "جمال", self.b1, in_both=True)
        mk = lambda name, start, hours, miles: vo.save_voyage({                                   # noqa: E731
            "name": name, "category_id": cat, "topic": "", "start_at": start, "end_at": start.replace(hour=16),
            "sea_hours": hours, "nautical_miles": miles})
        self.v1 = mk("طلعة 1", datetime(2026, 6, 10, 8, 0), 10.0, 50.0)
        self.v2 = mk("طلعة 2", datetime(2026, 5, 1, 8, 0), None, 20.0)
        self.v3 = mk("طلعة 3 قادمة", datetime(2026, 7, 1, 8, 0), 4.5, 30.0)
        for vid, people in ((self.v1, (self.p1, self.p2)), (self.v2, (self.p1, self.p3)), (self.v3, (self.p1,))):
            vo.set_members(vid, list(people))

    def stats(self, **kw):
        return {e["person_id"]: e for e in vo.person_statistics(now=NOW, **kw)["persons"]}

    def test_ship_statistics_lists_voyages_with_member_counts_newest_first(self):
        st = vo.statistics("all", now=NOW)
        self.assertEqual([v["id"] for v in st["voyages"]], [self.v3, self.v1, self.v2])
        by_id = {v["id"]: v for v in st["voyages"]}
        self.assertEqual((by_id[self.v1]["members"], by_id[self.v3]["members"]), (2, 1))
        self.assertIsNone(by_id[self.v2]["sea_hours"])                                           # غير معلوم لا صفر
        self.assertEqual(st["lifetime"]["count"], 3)
        narrowed = vo.statistics("custom", date(2026, 6, 1), date(2026, 6, 30), now=NOW)
        self.assertEqual([v["id"] for v in narrowed["voyages"]], [self.v1])

    def test_person_totals_full_hours_unknown_and_upcoming_rules(self):
        r = self.stats()
        self.assertEqual((r[self.p1]["count"], r[self.p1]["hours"], r[self.p1]["miles"]), (2, 10.0, 70.0))   # القادمة غير محتسبة
        self.assertEqual((r[self.p1]["hours_known"], r[self.p1]["missing_hours"]), (1, 1))
        self.assertEqual((r[self.p2]["hours"], r[self.p2]["miles"]), (10.0, 50.0))               # الطلعة كاملة لبلال أيضًا
        self.assertEqual((r[self.p3]["hours_known"], r[self.p3]["missing_hours"]), (0, 1))
        with_upcoming = self.stats(include_upcoming=True)
        self.assertEqual((with_upcoming[self.p1]["count"], with_upcoming[self.p1]["hours"]), (3, 14.5))

    def test_period_filter_sort_branch_text(self):
        june = self.stats(period="custom", custom_from=date(2026, 6, 1), custom_to=date(2026, 6, 30))
        self.assertEqual(sorted(june), sorted([self.p1, self.p2]))
        order = lambda **kw: [e["name"] for e in vo.person_statistics(now=NOW, **kw)["persons"]]  # noqa: E731
        self.assertEqual(order(sort_by="hours")[-1], "جمال")                                      # بلا ساعات معلومة أخيرًا
        self.assertEqual(order(sort_by="voyages")[0], "أحمد")
        self.assertEqual(order(branch_id=self.b2), ["بلال"])
        self.assertEqual(order(text="ملاحه"), ["أحمد"])                                            # الاختصاص «ملاحة»: التطبيع ة/ه يطابقها
        self.assertEqual(order(text="ملاحة"), ["أحمد"])
        sv.lookup_add("person", "هاني", in_both=True)                                                            # فرد فعّال بلا طلعات
        self.assertNotIn("هاني", order())
        self.assertIn("هاني", order(include_zero=True))
        with self.assertRaises(AppError):
            vo.person_statistics(sort_by="غير موجود")

    def test_export_workbook_content_permissions_and_audit(self):
        import openpyxl
        login("viewer")
        with self.assertRaises(PermissionDenied):
            vo.export_person_statistics(now=NOW)
        login("editor")
        path = vo.export_person_statistics(sort_by="hours", now=NOW)
        wb = openpyxl.load_workbook(path)
        self.assertEqual(wb.sheetnames, ["ملخص الأفراد", "تفاصيل الطلعات", "ملاحظات"])
        summary = list(wb["ملخص الأفراد"].iter_rows(values_only=True))
        header = summary[0]
        rows = {r[header.index("الفرد")]: r for r in summary[1:]}
        self.assertEqual(rows["أحمد"][header.index("إجمالي ساعات الإبحار")], 10.0)
        self.assertEqual(rows["جمال"][header.index("إجمالي ساعات الإبحار")], "غير مسجل")
        self.assertEqual(len(list(wb["تفاصيل الطلعات"].iter_rows())) - 1, 2 + 1 + 1)               # أحمد 2، بلال 1، جمال 1
        login("admin")
        self.assertTrue(any(a.action == "export" and "voyage_person_stats" in (a.entity or "") for a in sv.list_audit("")))

    def test_export_with_nothing_to_export_is_rejected(self):
        login("admin")
        with self.assertRaises(AppError):
            vo.export_person_statistics(period="custom", custom_from=date(2020, 1, 1), custom_to=date(2020, 1, 2), now=NOW)


if __name__ == "__main__":
    unittest.main()
