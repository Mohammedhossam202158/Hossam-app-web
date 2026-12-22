"""المرحلة 6: حسابات متابعة التوزيعات الإلكترونية النقية (الحالة، الاستحقاق والتأخر، الترتيب، المرشّحات، المؤشرات). بلا SQLAlchemy ولا PySide6.
التشغيل:  python -m unittest tests.test_phase6_rules -v"""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import dist_rules as dr  # noqa: E402

T0 = datetime(2026, 6, 1, 8, 0)           # تاريخ التوزيع
DUE = T0 + timedelta(days=2)              # الاستحقاق بمهلة يومين


def ev(kind, who, at):
    return (kind, who, at)


def row(state, late=False, distributed=T0, overdue=None, confirmed_at=None):
    return {"state": state, "late": late, "distributed_at": distributed, "overdue_by": overdue, "confirmed_at": confirmed_at}


class TestDueDays(unittest.TestCase):
    def test_parse(self):
        """أُلغيت مهلة اليومين (الخطة النهائية 3.1): لا مهلة مهما كان الإعداد القديم."""
        for raw in (3, "5", 365, None, "", "abc", 0, -1, 366, [], {}):
            self.assertEqual(dr.parse_due_days(raw), 0, raw)
        self.assertEqual(dr.DEFAULT_DUE_DAYS, 0)


class TestEvaluateTarget(unittest.TestCase):
    def test_new_needs_confirmation_immediately_without_any_deadline(self):
        for now in (T0, T0 + timedelta(minutes=1), DUE + timedelta(days=1, hours=5)):
            r = dr.evaluate_target(T0, [], now, 2)                       # المهلة المُمرَّرة تُهمَل
            self.assertEqual((r["state"], r["late"], r["due_at"], r["overdue_by"]), (dr.NEW, False, None, None))
            self.assertEqual(r["waiting_for"], now - T0)                  # المدة منذ إضافته

    def test_opening_alone_does_not_complete_the_confirmation_task(self):
        r = dr.evaluate_target(T0, [ev("opened", "أحمد", T0 + timedelta(hours=5))], DUE + timedelta(hours=1), 2)
        self.assertEqual((r["state"], r["confirmed_at"], r["confirmed_by"]), (dr.OPENED, None, ""))
        self.assertIsNotNone(r["waiting_for"])                           # ما زال ينتظر تأكيد الاطلاع
        self.assertEqual((r["opened_by"], r["opened_at"]), ("أحمد", T0 + timedelta(hours=5)))

    def test_confirmed_is_never_late_even_when_confirmed_after_due(self):
        events = [ev("opened", "أحمد", DUE + timedelta(days=3)), ev("confirmed", "أحمد", DUE + timedelta(days=3, minutes=1))]
        r = dr.evaluate_target(T0, events, DUE + timedelta(days=10), 2)
        self.assertEqual((r["state"], r["late"], r["overdue_by"]), (dr.CONFIRMED, False, None))
        self.assertEqual((r["confirmed_by"], r["confirmed_at"]), ("أحمد", DUE + timedelta(days=3, minutes=1)))

    def test_first_open_and_distinct_openers_in_order(self):
        events = [ev("opened", "بلال", T0 + timedelta(hours=1)), ev("opened", "أحمد", T0 + timedelta(hours=2)),
                  ev("opened", "بلال", T0 + timedelta(hours=3))]
        r = dr.evaluate_target(T0, events, T0 + timedelta(hours=4), 2)
        self.assertEqual((r["opened_at"], r["opened_by"], r["opened_count"]), (T0 + timedelta(hours=1), "بلال، أحمد", 3))

    def test_missing_distribution_date_is_never_late(self):
        r = dr.evaluate_target(None, [], datetime(2030, 1, 1), 2)
        self.assertEqual((r["due_at"], r["late"]), (None, False))

    def test_due_days_no_longer_changes_anything(self):
        now = T0 + timedelta(days=3)
        self.assertEqual(dr.evaluate_target(T0, [], now, 2), dr.evaluate_target(T0, [], now, 5))

    def test_labels_separate_open_from_confirm(self):
        self.assertNotEqual(dr.STATUS_LABELS[dr.OPENED], dr.STATUS_LABELS[dr.CONFIRMED])


class TestFilterSummarySort(unittest.TestCase):
    def setUp(self):
        self.rows = [row(dr.NEW), row(dr.NEW, late=True, overdue=timedelta(days=1)), row(dr.OPENED), row(dr.OPENED, late=True, overdue=timedelta(days=3)),
                     row(dr.CONFIRMED), row(dr.CONFIRMED)]

    def test_matches(self):
        count = lambda status: sum(dr.matches(status, r) for r in self.rows)      # noqa: E731
        self.assertEqual((count("all"), count("pending"), count("new"), count("opened"), count("confirmed"), count("late")),
                         (6, 4, 2, 2, 2, 2))

    def test_summary_and_rate(self):
        sm = dr.summarize(self.rows)
        self.assertEqual((sm["total"], sm["new"], sm["opened"], sm["confirmed"], sm["late"], sm["pending"], sm["rate"]),
                         (6, 2, 2, 2, 2, 4, 33))
        self.assertEqual(dr.summarize([])["rate"], 0)
        thirds = dr.summarize([row(dr.CONFIRMED), row(dr.CONFIRMED), row(dr.NEW)])
        self.assertEqual(thirds["rate"], 67)
        self.assertEqual(dr.summarize([row(dr.CONFIRMED)])["late"], 0)                 # المؤكَّد لا يُحسب متأخرًا

    def test_sort_late_first_then_oldest_waiting_then_newest_confirmed(self):
        a = row(dr.NEW, late=True, overdue=timedelta(days=1)); a["id"] = "late1"
        b = row(dr.OPENED, late=True, overdue=timedelta(days=3)); b["id"] = "late3"
        c = row(dr.NEW, distributed=T0 + timedelta(hours=5)); c["id"] = "wait_new"
        d = row(dr.OPENED, distributed=T0 + timedelta(hours=1)); d["id"] = "wait_old"
        e = row(dr.CONFIRMED, confirmed_at=T0 + timedelta(days=1)); e["id"] = "done_old"
        f = row(dr.CONFIRMED, confirmed_at=T0 + timedelta(days=2)); f["id"] = "done_new"
        ordered = [r["id"] for r in dr.sort_rows([e, c, a, f, d, b])]
        self.assertEqual(ordered, ["late3", "late1", "wait_old", "wait_new", "done_new", "done_old"])

    def test_every_filter_status_has_a_label(self):
        self.assertEqual(set(dr.FOLLOW_STATUSES), {"pending", "new", "opened", "confirmed", "all"})
        self.assertEqual(dr.STATUS_LABELS[dr.OPENED], "تم فتح المرفق ولم يتم تأكيد الاطلاع")


if __name__ == "__main__":
    unittest.main()
