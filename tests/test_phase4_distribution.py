"""المرحلة 4: أساس التوزيع الإلكتروني: الأعمال الإضافية والمصرّح لهم (بتاريخ)، وهدف «عمل إضافي» ونوع التوزيع في التوزيعة الحالية.
تحتاج: pip install -r requirements.txt   وتعمل على قاعدة ومجلدات مؤقتة.   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import clock, reports, security, services as sv  # noqa: E402
from app.database import Base, PositionPerson, RecordTarget, Session  # noqa: E402
from app.security import AppError, CurrentUser, PermissionDenied  # noqa: E402

ATT = [{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}]


def login(role="admin"):
    security.login(CurrentUser(1, role, role, role))


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


def add_paper_target(kind, record_id, target_type, target_id):
    """صف توزيعة قديم (ورقي) كما كان قبل التوزيع الإلكتروني التلقائي."""
    from app.database import RecordTarget
    with Session() as s, s.begin():
        s.add(RecordTarget(kind=kind, record_id=record_id, target_type=target_type, target_id=target_id, electronic=False))


class TestPositions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        self.pos = sv.lookup_add("position", "رئيس لجنة")
        self.p1, self.p2, self.p3 = (sv.lookup_add("person", n, in_both=True) for n in ("أحمد", "بلال", "جمال"))
        self.branch = sv.lookup_add("branch", "فرع أ")

    def holders(self, pid=None):
        return sorted(h["person_id"] for h in sv.position_holders(pid or self.pos))

    def save(self, number, targets, cid=None):
        return sv.save(rec(number=number), cid, ATT if not cid else [], [], "correspondence", targets=targets)

    # ---- الأعمال الإضافية والمصرّح لهم
    def test_position_is_a_managed_lookup(self):
        names = [p.name for p in sv.lookup_list("position", False)]
        self.assertEqual(names, ["رئيس لجنة"])
        sv.lookup_update("position", self.pos, "رئيس اللجنة")
        sv.lookup_set_active("position", self.pos, False)
        self.assertFalse(sv.lookup_list("position", False)[0].is_active)
        with self.assertRaises(AppError):
            sv.lookup_add("position", "رئيس اللجنة")                                          # الاسم فريد

    def test_set_holders_keeps_history_when_people_change(self):
        sv.set_position_holders(self.pos, [self.p1, self.p2, self.p2])                         # التكرار يُتجاهل
        self.assertEqual(self.holders(), sorted([self.p1, self.p2]))
        self.assertEqual(sv.set_position_holders(self.pos, [self.p2, self.p3]), {"added": 1, "removed": 1})
        self.assertEqual(self.holders(), sorted([self.p2, self.p3]))
        with Session() as s:
            old = s.scalars(select(PositionPerson).where(PositionPerson.person_id == self.p1)).one()
        self.assertIsNotNone(old.valid_to)                                                     # التعيين أُغلق ولم يُحذف
        self.assertEqual(old.ended_by, "admin")
        sv.set_position_holders(self.pos, [self.p1, self.p2, self.p3])                         # إعادة تعيين: صف جديد، والقديم باقٍ
        hist = [h for h in sv.position_history(self.pos) if h["person_id"] == self.p1]
        self.assertEqual(len(hist), 2)
        self.assertEqual(sorted(h["valid_to"] is None for h in hist), [False, True])
        self.assertEqual(sv.set_position_holders(self.pos, [self.p1, self.p2, self.p3]), {"added": 0, "removed": 0})

    def test_holder_rules_inactive_unknown_and_permissions(self):
        sv.lookup_set_active("person", self.p3, False)
        with self.assertRaises(AppError):
            sv.set_position_holders(self.pos, [self.p3])                                       # لا يُعيَّن معطّل جديد
        with self.assertRaises(AppError):
            sv.set_position_holders(self.pos, [999999])
        with self.assertRaises(AppError):
            sv.set_position_holders(999999, [self.p1])
        login("viewer")
        self.assertEqual(self.holders(), [])                                                   # المشاهد يرى فقط
        with self.assertRaises(PermissionDenied):
            sv.set_position_holders(self.pos, [self.p1])
        login("editor")
        sv.set_position_holders(self.pos, [self.p1])                                           # المحرر مسموح (إدارة القوائم)
        login("admin")
        self.assertTrue(any(a.action == "position_holders_set" for a in sv.list_audit("")))

    def test_deactivated_holder_stays_authorized_until_removed(self):
        sv.set_position_holders(self.pos, [self.p1])
        sv.lookup_set_active("person", self.p1, False)
        self.assertEqual(self.holders(), [self.p1])
        self.assertFalse(sv.position_holders(self.pos)[0]["is_active"])

    # ---- التوزيعة: هدف عمل إضافي + نوع التوزيع
    def test_distribution_target_position_and_electronic_flag(self):
        rid = self.save("D1", {"branch": [self.branch], "position": [self.pos], "electronic": True})
        tg = sv.get_targets(rid, "correspondence")
        self.assertEqual((tg["branch"], tg["position"]), ([self.branch], [self.pos]))
        self.assertTrue(sv.get_distribution_electronic(rid, "correspondence"))
        with Session() as s:
            rows = s.scalars(select(RecordTarget).where(RecordTarget.record_id == rid)).all()
            self.assertTrue(all(r.electronic and r.electronic_at and r.electronic_by == "admin" for r in rows))

    def test_every_new_recipient_is_electronic_automatically_and_old_paper_rows_stay(self):
        rid = self.save("E1", {"branch": [self.branch]})                                        # بلا أي خيار: إلكتروني تلقائيًا
        self.assertTrue(sv.get_distribution_electronic(rid, "correspondence"))
        with Session() as s:
            first = s.scalars(select(RecordTarget).where(RecordTarget.record_id == rid)).one()
            token, at = first.dist_token, first.electronic_at
        self.save("E1", {"branch": [self.branch], "position": [self.pos]}, cid=rid)            # مستلم جديد يدخل تلقائيًا
        with Session() as s:
            rows = {r.target_type: r for r in s.scalars(select(RecordTarget).where(RecordTarget.record_id == rid))}
        self.assertTrue(all(r.electronic for r in rows.values()))
        self.assertEqual((rows["branch"].dist_token, rows["branch"].electronic_at), (token, at))   # الموجود لم يُعَد إنشاؤه ولم تتغير مهلته
        self.assertNotEqual(rows["position"].dist_token, token)
        paper = sv.save(rec(number="OLD"), None, ATT, [], "correspondence")
        add_paper_target("correspondence", paper, "branch", self.branch)                        # توزيعة قديمة ورقية
        self.save("OLD", {"branch": [self.branch], "position": [self.pos]}, cid=paper)
        with Session() as s:
            flags = {r.target_type: r.electronic for r in s.scalars(select(RecordTarget).where(RecordTarget.record_id == paper))}
        self.assertEqual(flags, {"branch": False, "position": True})                           # القديم ورقي كما هو، والجديد إلكتروني
    def test_inactive_position_not_selectable_for_new_but_kept_on_old(self):
        rid = self.save("K1", {"position": [self.pos], "electronic": True})
        sv.lookup_set_active("position", self.pos, False)
        self.assertEqual(sv.get_targets(rid, "correspondence")["position"], [self.pos])        # القديم محفوظ باسمه
        self.save("K1", {"position": [self.pos], "electronic": True}, cid=rid)                 # إعادة حفظه كما هو: مسموح
        with self.assertRaises(AppError):
            self.save("K2", {"position": [self.pos]})                                          # اختيار جديد لوظيفة معطّلة: مرفوض

    def test_presentation_and_response_accept_additional_works(self):
        rid = sv.save(rec(number="T1"), None, ATT, [], "correspondence",
                      tasks={"present": {"branch": [self.branch], "department": [], "person": [], "position": [self.pos]},
                             "response": {"branch": [], "department": [], "person": [], "position": [self.pos]}})
        for purpose in ("present", "response"):
            sel = sv.get_task_selection(rid, "correspondence", purpose)
            self.assertEqual([t[0] for t in sel["position"]], [self.pos], purpose)             # العمل الإضافي صار هدف عرض ورد فعليًا
        rows = sv.list_presentations(rid, "correspondence", "present")
        self.assertIn(("position", self.pos), {(t["target_type"], t["target_id"]) for t in rows})
    def test_export_shows_position_and_distribution_type(self):
        import openpyxl
        self.save("X1", {"branch": [self.branch], "position": [self.pos], "electronic": True})
        wb = openpyxl.load_workbook(reports.export_records(reports.Filters(), "correspondence"))
        cells = {str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value}
        self.assertTrue(any("رئيس لجنة" in v and "فرع أ" in v for v in cells), "عمود التوزيعة يضم العمل الإضافي")
        sheet = list(wb["التوزيعة"].iter_rows(values_only=True))
        header = sheet[0]
        rows = {r[header.index("الاسم")]: r for r in sheet[1:]}
        self.assertEqual(rows["رئيس لجنة"][header.index("نوع التوزيع")], "إلكتروني")
        self.assertEqual(rows["رئيس لجنة"][header.index("النوع")], "عمل إضافي")
        self.assertEqual(rows["القائد"][header.index("نوع التوزيع")], "ورقي")                  # الثابتون يبقون ورقيين

    def test_search_and_listing_do_not_break_with_position_targets(self):
        self.save("S1", {"position": [self.pos], "electronic": True})
        self.assertEqual(reports.search_records(reports.Filters(text="S1"), "correspondence").total, 1)
        self.assertEqual(reports.search_records(reports.Filters(), "correspondence").total, 1)


if __name__ == "__main__":
    unittest.main()
