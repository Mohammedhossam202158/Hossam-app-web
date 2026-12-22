"""المرحلة 1: الجهات المتعددة (الوارد إليها / الصادر إليها) في المكاتبات والإشارات: الفلترة والتصدير وسجل العمليات، ووقت الاستلام.
تحتاج: pip install -r requirements.txt   وتعمل على قاعدة ومجلدات مؤقتة.   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from datetime import time as dtime
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import clock, reports, security, services as sv  # noqa: E402
from app.database import Base, Correspondence, Session  # noqa: E402
from app.security import CurrentUser  # noqa: E402

ATT = [{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}]
KINDS = ("correspondence", "signal")


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


class TestPhase1Entities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        security.login(CurrentUser(1, "admin", "admin", "admin"))
        self.a, self.b, self.c = (sv.lookup_add("entity", n) for n in ("جهة أ", "جهة ب", "جهة ج"))

    def total(self, kind, **flt):
        return reports.search_records(reports.Filters(**flt), kind).total

    def test_directed_filter_matches_any_of_multiple_entities(self):
        for kind in KINDS:
            sv.save(rec("وارد", "IN1", directed_entity_ids=[self.a, self.b]), None, ATT, [], kind)
            sv.save(rec("وارد", "IN2", directed_entity_ids=[self.c]), None, ATT, [], kind)
            sv.save(rec("صادر", "OUT1", recipient_entity_ids=[self.a, self.b]), None, ATT, [], kind)
            with self.subTest(kind=kind):
                self.assertEqual(self.total(kind, intended_entity_id=self.a), 1)     # الوارد فقط (لا الصادر إليها)
                self.assertEqual(self.total(kind, intended_entity_id=self.b), 1)
                self.assertEqual(self.total(kind, intended_entity_id=self.c), 1)
                self.assertEqual(self.total(kind, outgoing_entity_id=self.a), 1)     # الصادر إليها متعددة كذلك
                self.assertEqual(self.total(kind, outgoing_entity_id=self.b), 1)
                self.assertEqual(self.total(kind, outgoing_entity_id=self.c), 0)
                self.assertEqual(self.total(kind), 3)

    def test_dashboard_entity_filter_counts_directed(self):
        sv.save(rec("وارد", "IN1", directed_entity_ids=[self.a, self.b]), None, ATT, [], "correspondence")
        ind = reports.dashboard(reports.Filters(intended_entity_id=self.b))["indicators"]
        self.assertEqual(ind["correspondence_وارد"], 1)

    def test_export_lists_every_entity_in_one_cell(self):
        sv.save(rec("وارد", "IN1", directed_entity_ids=[self.a, self.b]), None, ATT, [], "correspondence")
        sv.save(rec("صادر", "OUT1", recipient_entity_ids=[self.a, self.c]), None, ATT, [], "correspondence")
        import openpyxl
        wb = openpyxl.load_workbook(reports.export_records(reports.Filters(), "correspondence"))
        cells = {str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value}
        self.assertTrue(any("جهة أ" in v and "جهة ب" in v for v in cells), "الجهات الوارد إليها كلها في خلية واحدة")
        self.assertTrue(any("جهة أ" in v and "جهة ج" in v for v in cells), "الجهات الصادر إليها كلها في خلية واحدة")

    def test_edit_entities_is_audited_and_keeps_all_links(self):
        rid = sv.save(rec("وارد", "IN1", directed_entity_ids=[self.a]), None, ATT, [], "correspondence")
        sv.save(rec("وارد", "IN1", directed_entity_ids=[self.a, self.b]), rid, [], [], "correspondence")
        self.assertEqual(sv.record_entity_ids("correspondence", rid)["directed"], [self.a, self.b])
        self.assertTrue(any("الجهات الوارد إليها" in (a.details or "") for a in sv.list_audit("")), "التغيير في سجل العمليات")

    def test_received_time_is_optional_and_old_records_stay_unknown(self):
        with Session() as s, s.begin():                       # سجل قديم بلا وقت استلام
            old = Correspondence(type="وارد", number="OLD", date=clock.now().date(), title="قديم", received_at=clock.now())
            s.add(old); s.flush(); old_id = old.id
        self.assertIsNone(sv.get(old_id).received_time)
        no_time = sv.save(rec("وارد", "N1"), None, ATT, [], "correspondence")
        self.assertIsNone(sv.get(no_time).received_time)         # بلا تحديد: لا وقت افتراضي
        with_time = sv.save(rec("وارد", "N2", received_time=dtime(9, 30)), None, ATT, [], "correspondence")
        got = sv.get(with_time)
        self.assertEqual(got.received_time, dtime(9, 30))
        self.assertEqual(got.date, clock.now().date())           # التاريخ لا يتأثر


if __name__ == "__main__":
    unittest.main()
