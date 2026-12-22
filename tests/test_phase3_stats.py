"""المرحلة 3: حسابات إحصائيات الأفراد (app/crew_stats.py): ساعات ومسافة الطلعة كاملة لكل فرد، غير المسجل ≠ صفر، الفترة، الترتيب.
دوال نقية: لا تحتاج SQLAlchemy ولا PySide6.   التشغيل:  python -m unittest tests.test_phase3_stats -v"""
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import crew_stats as cs  # noqa: E402


def voyage(vid, start, hours, miles, state="completed", name=None, category="تدريب"):
    return {"id": vid, "name": name or f"طلعة {vid}", "category": category, "start_at": start,
            "end_at": start.replace(hour=16), "sea_hours": hours, "nautical_miles": miles, "state": {"key": state, "label": state}}


def person(pid, name, rank="", specialty="", branch_id=None, active=True):
    return NS(id=pid, name=name, rank=rank, specialty=specialty, branch_id=branch_id, is_active=active)


D = lambda m, d: datetime(2026, m, d, 8, 0)      # noqa: E731


class TestPersonStats(unittest.TestCase):
    def setUp(self):
        self.voyages = [voyage(1, D(1, 10), 10.0, 50.0), voyage(2, D(2, 10), None, 20.0), voyage(3, D(3, 10), 0.0, 0.0),
                        voyage(4, D(4, 10), 4.5, 30.5, state="upcoming")]
        self.persons = [person(1, "أحمد", "رائد", "ملاحة", branch_id=1), person(2, "بلال", "نقيب", branch_id=2),
                        person(3, "جمال", branch_id=1), person(4, "دالية", active=False), person(5, "هاني")]
        self.branches = {1: "فرع أ", 2: "فرع ب"}
        self.links = [(1, 1), (1, 2), (2, 1), (2, 3), (3, 2), (3, 4), (4, 1)]

    def run_stats(self, **kw):
        return {e["person_id"]: e for e in cs.aggregate_persons(self.voyages, self.links, self.persons, self.branches, **kw)}

    def test_full_hours_and_miles_for_every_participant_without_splitting(self):
        r = self.run_stats()
        self.assertEqual((r[1]["hours"], r[2]["hours"]), (10.0, 10.0))              # الطلعة 1 كاملة لكل من الاثنين
        self.assertEqual((r[1]["miles"], r[2]["miles"]), (70.0, 50.0))              # أحمد: 50 + 20، بلال: 50 + 0

    def test_unrecorded_is_unknown_not_zero(self):
        r = self.run_stats()
        self.assertEqual((r[1]["hours_known"], r[1]["missing_hours"]), (1, 1))       # الطلعة 2 بلا ساعات: ناقصة لا صفر
        self.assertEqual((r[3]["hours"], r[3]["hours_known"], r[3]["missing_hours"]), (0.0, 0, 1))   # كل طلعاته بلا ساعات: لا أساس للمجموع
        self.assertEqual(r[3]["miles_known"], 1)

    def test_explicit_zero_is_a_known_value(self):
        r = self.run_stats()
        self.assertEqual((r[4]["hours"], r[4]["hours_known"], r[4]["missing_hours"]), (0.0, 1, 0))   # الطلعة 3 سُجلت صفرًا
        self.assertEqual(r[4]["miles_known"], 1)

    def test_upcoming_excluded_by_default_and_not_counted_missing(self):
        self.assertEqual(self.run_stats()[1]["count"], 2)
        r = self.run_stats(include_upcoming=True)
        self.assertEqual((r[1]["count"], r[1]["hours"], r[1]["miles"]), (3, 14.5, 100.5))
        self.voyages[3]["sea_hours"] = None
        r = self.run_stats(include_upcoming=True)
        self.assertEqual(r[1]["missing_hours"], 1)                                   # القادمة بلا ساعات ليست «ناقصة»

    def test_period_filter_by_start_date_inclusive(self):
        r = self.run_stats(d_from=date(2026, 2, 10), d_to=date(2026, 3, 10))
        self.assertEqual(sorted(r), [1, 2, 3, 4])
        self.assertEqual(r[1]["count"], 1)                                           # الطلعة 2 فقط (حدّا الفترة شاملان)
        r = self.run_stats(d_from=date(2026, 1, 11), d_to=date(2026, 2, 9))
        self.assertEqual(r, {})                                                      # لا طلعة بدايتها داخل الفترة
        self.assertEqual(self.run_stats(d_to=date(2026, 1, 10))[1]["count"], 1)

    def test_details_are_newest_first_with_dates(self):
        v = self.run_stats()[1]["voyages"]
        self.assertEqual([x["voyage_id"] for x in v], [2, 1])
        self.assertEqual(v[1]["start_at"], D(1, 10))
        self.assertEqual((v[0]["sea_hours"], v[0]["nautical_miles"]), (None, 20.0))

    def test_sorting(self):
        names = lambda **kw: [e["name"] for e in cs.aggregate_persons(self.voyages, self.links, self.persons, self.branches, **kw)]   # noqa: E731
        self.assertEqual(names(sort_by="voyages")[:2], ["أحمد", "بلال"])             # 2 طلعة لكل منهما ثم الأكثر ساعات
        self.assertEqual(names(sort_by="hours"), ["أحمد", "بلال", "دالية", "جمال"])   # من لا ساعات معلومة له (جمال) أخيرًا
        self.assertEqual(names(sort_by="miles")[0], "أحمد")
        self.assertEqual(names(sort_by="name"), sorted(names(sort_by="name")))
        self.assertEqual(names(sort_by="voyages", include_zero=True)[-1], "هاني")      # بلا طلعات في آخر القائمة

    def test_filters_text_branch_zero_and_inactive_history(self):
        self.assertEqual([e["name"] for e in cs.aggregate_persons(self.voyages, self.links, self.persons, self.branches, branch_id=1)],
                         ["أحمد", "جمال"])
        found = cs.aggregate_persons(self.voyages, self.links, self.persons, self.branches, text="ملاحه")      # ة/ه موحّدة
        self.assertEqual([e["name"] for e in found], ["أحمد"])
        self.assertEqual(len(cs.aggregate_persons(self.voyages, self.links, self.persons, self.branches, include_zero=True)), 5)         # الأربعة أصحاب الطلعات (ومنهم المعطّل) + هاني الفعّال بلا طلعات
        self.assertIn(4, self.run_stats())                                            # المعطّل يبقى في إحصائيات ماضيه
        self.assertNotIn(5, self.run_stats())

    def test_missing_person_or_voyage_and_duplicate_links_ignored(self):
        links = self.links + [(1, 1), (99, 1), (1, 99)]
        r = {e["person_id"]: e for e in cs.aggregate_persons(self.voyages, links, self.persons, self.branches)}
        self.assertEqual(r[1]["count"], 2)
        self.assertEqual(r[1]["hours"], 10.0)

    def test_rounding_and_validation(self):
        v = [voyage(1, D(1, 1), 0.1, 0.1), voyage(2, D(1, 2), 0.2, 0.2)]
        r = cs.aggregate_persons(v, [(1, 1), (2, 1)], [person(1, "س")], {})
        self.assertEqual((r[0]["hours"], r[0]["miles"]), (0.3, 0.3))
        self.assertEqual(r[0]["branch"], "")


if __name__ == "__main__":
    unittest.main()
