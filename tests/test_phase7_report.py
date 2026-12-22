"""المرحلة 7: تقرير المتابعة القابل للطباعة (التحويل للصفوف الموحدة، التصفية، منع التكرار، التجميع، HTML عربي، ملف Word).
الجزء النقي بلا SQLAlchemy ولا PySide6.   التشغيل:  python -m unittest tests.test_phase7_report -v"""
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import follow_report as fr  # noqa: E402
from app import workflow  # noqa: E402

NOW = datetime(2026, 6, 20, 12, 0)
REQS = (("success_report", "تقرير النجاح"), ("crew_list", "كشف الطاقم"), ("sea_hours", "ساعات الإبحار"), ("nautical_miles", "الأميال البحرية"))


def item(purpose="response", state=workflow.OVERDUE, deadline=NOW - timedelta(days=2), kind="correspondence", rid=1, target="فرع: الملاحة", **kw):
    d = {"kind": kind, "record_id": rid, "number": "55", "type": "وارد", "date": date(2026, 6, 1), "title": "طلب بيانات", "party": "إدارة الموانئ",
         "department": "قسم 1", "target": target, "category": "رد من فرع", "state": state, "state_label": "⛔ متأخر", "deadline": deadline,
         "since": NOW - timedelta(days=5), "purpose": purpose, "target_type": "branch", "target_id": 7}
    d.update(kw)
    return d


def dist(rid=3, state="new", overdue=timedelta(days=1, hours=2), name="أحمد"):
    return {"kind": "signal", "record_id": rid, "number": "S9", "rtype": "وارد", "title": "إشارة عاجلة", "target_type": "person", "target_id": 4,
            "target_label": "فرد", "target_name": name, "distributed_at": NOW - timedelta(days=3), "due_at": NOW - overdue, "state": state,
            "state_label": "لم يُطّلع عليها" if state == "new" else "فُتح المرفق ولم يُؤكَّد الاطلاع", "late": True, "overdue_by": overdue}


def visit(vid=1, end=date(2026, 6, 10), company="شركة س"):
    return {"id": vid, "company": company, "subject": "تفتيش", "visit_type": "فني", "start_date": date(2026, 6, 8), "end_date": end,
            "responsible": "بلال", "scope": "فرع: الملاحة", "state": {"key": "needs_report", "label": "انتهت — تحتاج تقريرًا"}}


def voyage(vid=1, reqs=None):
    reqs = reqs or {"success_report": False, "crew_list": True, "sea_hours": True, "nautical_miles": False}
    return {"id": vid, "name": "طلعة تدريب 4", "category": "تدريب", "topic": "إبحار", "start_at": datetime(2026, 6, 10, 8), "end_at": datetime(2026, 6, 10, 16),
            "requirements": reqs, "state": {"key": "needs_completion", "label": "تحتاج استكمال"}}


class TestRows(unittest.TestCase):
    def test_item_rows_only_overdue_and_split_reply_from_present(self):
        rows = fr.item_rows([item("response"), item("present", rid=2), item("response", state="pending", rid=3),
                             item("response", state="missing", deadline=None, rid=4)], NOW)
        self.assertEqual([r["type"] for r in rows], ["reply", "present"])               # المتأخر فقط، والنوعان منفصلان
        reply = rows[0]
        self.assertEqual((reply["record_kind"], reply["subject"], reply["number"], reply["party"]), ("مكاتبة وارد", "طلب بيانات", "55", "فرع: الملاحة"))
        self.assertEqual((reply["delay"], reply["required"]), (timedelta(days=2), "الرد على المكاتبة"))
        self.assertEqual(rows[1]["required"], "إنجاز العرض واعتماده")

    def test_signal_wording(self):
        row = fr.item_rows([item("response", kind="signal")], NOW)[0]
        self.assertEqual((row["record_kind"], row["required"]), ("إشارة وارد", "الرد على الإشارة"))

    def test_dist_row_required_depends_on_state(self):
        new, opened = fr.dist_row(dist(state="new")), fr.dist_row(dist(rid=5, state="opened"))
        self.assertEqual(new["required"], "فتح المرفق من البرنامج ثم تأكيد الاطلاع")
        self.assertEqual(opened["required"], "تأكيد الاطلاع")
        self.assertEqual((new["party"], new["record_kind"], new["type"]), ("فرد: أحمد", "إشارة وارد", "dist"))
        self.assertEqual(new["status"], "لم يُطّلع عليها")                                       # بلا «متأخر»: لا مهلة
        self.assertIsNone(new["due_at"])
        self.assertEqual(new["delay"], None)

    def test_visit_row(self):
        row = fr.visit_row(visit(), date(2026, 6, 20))
        self.assertEqual((row["record_kind"], row["subject"], row["delay"], row["party"]), ("زيارة", "شركة س — تفتيش", timedelta(days=10), "بلال"))
        self.assertEqual(row["due_at"], date(2026, 6, 10))
        self.assertIn("تقرير نجاح", row["required"])
        self.assertIsNone(fr.visit_row(visit(end=date(2026, 6, 20)), date(2026, 6, 20))["delay"])     # انتهت اليوم: لا تأخير بعد

    def test_voyage_row_lists_missing_requirements_only(self):
        row = fr.voyage_row(voyage(), NOW, REQS)
        self.assertEqual(row["required"], "استكمال: تقرير النجاح، الأميال البحرية")
        self.assertEqual((row["record_kind"], row["subject"]), ("طلعة إبحار", "طلعة تدريب 4 (تدريب)"))
        self.assertEqual(row["delay"], NOW - datetime(2026, 6, 10, 16))


class TestFilterDedupeGroup(unittest.TestCase):
    def setUp(self):
        self.rows = (fr.item_rows([item("response"), item("present", rid=2, target="قسم: الاتصالات", deadline=NOW - timedelta(days=9))], NOW)
                     + [fr.dist_row(dist()), fr.visit_row(visit(), NOW.date()), fr.voyage_row(voyage(), NOW, REQS)])

    def test_type_filter(self):
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, {"visits", "voyages"})}, {"visits", "voyages"})
        self.assertEqual(len(fr.apply_filters(self.rows, None)), 5)
        self.assertEqual(fr.apply_filters(self.rows, set()), [])

    def test_period_filter_by_due_date_inclusive(self):
        on_day = fr.apply_filters(self.rows, None, date(2026, 6, 10), date(2026, 6, 10))      # الطرفان شاملان: الزيارة والطلعة استحقاقهما 10/6
        self.assertEqual({r["type"] for r in on_day}, {"visits", "voyages"})
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, None, date(2026, 6, 11), date(2026, 6, 20))}, {"present", "reply", "dist"})
        dist_day = next(r["registered_at"] for r in self.rows if r["type"] == "dist").date()            # التوزيع الإلكتروني بلا استحقاق: يُصفّى بتاريخ إضافته
        self.assertIn("dist", {r["type"] for r in fr.apply_filters(self.rows, None, dist_day, dist_day)})
        self.assertNotIn("dist", {r["type"] for r in fr.apply_filters(self.rows, None, dist_day + timedelta(days=1), None)})
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, None, None, date(2026, 6, 10))}, {"visits", "voyages"})
        self.assertEqual(fr.apply_filters(self.rows, None, None, date(2026, 6, 9)), [])
        self.assertEqual(fr.apply_filters(self.rows, None, date(2030, 1, 1), None), [])
        no_due = [dict(self.rows[0], due_at=None)]
        self.assertEqual(fr.apply_filters(no_due, None, date(2020, 1, 1), None), [])      # بلا استحقاق يُستبعد عند تحديد فترة
        self.assertEqual(len(fr.apply_filters(no_due, None)), 1)

    def test_party_filter_arabic_normalised(self):
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, None, party="الاتصالات")}, {"present"})
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, None, party="ملاحه")}, {"reply", "visits"})      # ة/ه موحّدة
        self.assertEqual({r["type"] for r in fr.apply_filters(self.rows, None, party="إدارة الموانئ")}, {"reply", "present"})   # جهة السجل
        self.assertEqual(fr.apply_filters(self.rows, None, party="غير موجود"), [])

    def test_dedupe_keeps_first_occurrence_only(self):
        twice = fr.item_rows([item("response"), item("response")], NOW) + [fr.dist_row(dist()), fr.dist_row(dist())]
        self.assertEqual(len(fr.dedupe(twice)), 2)
        diff = fr.item_rows([item("response"), item("response", target="قسم: آخر")], NOW)
        self.assertEqual(len(fr.dedupe(diff)), 2)                                           # هدف مختلف = عمل مختلف

    def test_group_order_and_sorting_by_delay(self):
        grouped = fr.group(self.rows + fr.item_rows([item("response", rid=9, deadline=NOW - timedelta(days=30))], NOW))
        self.assertEqual(list(grouped), list(fr.TYPES))
        self.assertEqual([r["delay"] for r in grouped["reply"]], [timedelta(days=30), timedelta(days=2)])    # الأكثر تأخرًا أولًا
        self.assertEqual(fr.summary(grouped), {"dist": 1, "reply": 2, "present": 1, "visits": 1, "voyages": 1})


class TestHtml(unittest.TestCase):
    META = {"title": "تقرير المتابعة", "generated_at": NOW, "by": "المدير", "types": set(fr.TYPES), "filters": "الأنواع: كل أنواع المتابعة"}

    def grouped(self, **extra):
        return fr.group([fr.dist_row(dist())] + fr.item_rows([item("response")], NOW) + [fr.visit_row(visit(), NOW.date())])

    def test_structure_columns_sections_and_summary(self):
        doc = fr.build_html(self.grouped(), self.META)
        self.assertIn("dir='rtl'", doc)
        for col in fr.COLUMNS:
            self.assertIn(f"<th>{col}</th>", doc)
        for key in ("dist", "reply", "visits"):
            self.assertIn(fr.TYPES[key], doc)
        self.assertNotIn(fr.TYPES["voyages"] + " (", doc)                                   # لا قسم فارغ لنوع بلا صفوف
        self.assertIn("<b>3</b>", doc)                                                       # الإجمالي
        self.assertIn("20/06/2026 12:00", doc)
        self.assertIn("المدير", doc)

    def test_values_are_html_escaped(self):
        rows = fr.item_rows([item("response", title="<script>alert(1)</script> & أخرى")], NOW)
        doc = fr.build_html(fr.group(rows), self.META)
        self.assertNotIn("<script>", doc)
        self.assertIn("&lt;script&gt;", doc)

    def test_empty_report_message_and_selected_types_only(self):
        meta = dict(self.META, types={"voyages"})
        doc = fr.build_html(fr.group([]), meta)
        self.assertIn("لا توجد أعمال متأخرة أو غير مكتملة", doc)
        self.assertIn(fr.TYPES["voyages"], doc)
        self.assertNotIn(fr.TYPES["dist"], doc)                                              # النوع غير المختار لا يظهر حتى في الملخص

    def test_word_variant_has_landscape_and_office_namespaces(self):
        doc = fr.build_html(self.grouped(), self.META, word=True)
        self.assertIn("mso-page-orientation: landscape", doc)
        self.assertIn("WordSection1", doc)
        self.assertIn("urn:schemas-microsoft-com:office:word", doc)
        self.assertIn("<meta charset='utf-8'>", doc)
        self.assertNotIn("WordSection1", fr.build_html(self.grouped(), self.META))           # الوضع العادي بلا ترويسة Word

    def test_late_delay_highlighted_and_missing_delay_is_dash(self):
        late = fr.build_html(self.grouped(), self.META)
        self.assertIn("<span class='late'>", late)
        no_delay = fr.group([fr.visit_row(visit(end=NOW.date()), NOW.date())])
        self.assertNotIn("<span class='late'>", fr.build_html(no_delay, dict(self.META, types={"visits"})))

    def test_describe_filters(self):
        self.assertEqual(fr.describe_filters(set(fr.TYPES), None, None, "", True), "الأنواع: كل أنواع المتابعة")
        text = fr.describe_filters({"dist", "visits"}, date(2026, 6, 1), date(2026, 6, 30), " فرع ", False)
        self.assertIn(fr.TYPES["dist"], text)
        self.assertIn("01/06/2026", text)
        self.assertIn("30/06/2026", text)
        self.assertIn("الجهة/الشخص: فرع", text)


if __name__ == "__main__":
    unittest.main()
