"""المرحلة 2: أفراد الطاقم وربطهم بالطلعات (رتبة/اختصاص الشخص، كشف المشاركين: إضافة وتعديل وإزالة، بلا تكرار، كثير ← كثير).
تحتاج: pip install -r requirements.txt   وتعمل على قاعدة ومجلدات مؤقتة.   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app import security, services as sv, voyages as vo  # noqa: E402
from app.database import Base, Session, VoyageMember  # noqa: E402
from app.security import AppError, CurrentUser, PermissionDenied  # noqa: E402


def login(role="admin"):
    security.login(CurrentUser(1, role, role, role))


class TestVoyageCrew(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        self.cat = sv.lookup_add("voyage_category", "تدريب")
        self.branch = sv.lookup_add("branch", "فرع الملاحة")
        self.p1 = sv.lookup_add("person", "أحمد", self.branch, None, "رائد", "ضابط ملاحة", in_both=True)
        self.p2 = sv.lookup_add("person", "بلال", None, None, "نقيب", in_both=True)
        self.p3 = sv.lookup_add("person", "جمال", in_both=True)
        self.v1 = self.voyage("طلعة 1")
        self.v2 = self.voyage("طلعة 2", sea_hours=5.0, nautical_miles=30.0)

    def voyage(self, name, **kw):
        d = {"name": name, "category_id": self.cat, "topic": "تدريب", "start_at": datetime(2026, 6, 10, 8, 0),
             "end_at": datetime(2026, 6, 10, 16, 0)}
        d.update(kw)
        return vo.save_voyage(d)

    def member_ids(self, vid):
        return [m["person_id"] for m in vo.get_members(vid)]

    # ---- بيانات الفرد في إدارة القوائم
    def test_person_rank_and_specialty_add_update_and_unchanged_when_none(self):
        p = {x.id: x for x in sv.lookup_list("person", False)}[self.p1]
        self.assertEqual((p.rank, p.specialty), ("رائد", "ضابط ملاحة"))
        sv.lookup_update("person", self.p1, "أحمد", self.branch, None, "مقدم", None)       # specialty=None: بلا تغيير
        p = {x.id: x for x in sv.lookup_list("person", False)}[self.p1]
        self.assertEqual((p.rank, p.specialty), ("مقدم", "ضابط ملاحة"))
        sv.lookup_update("person", self.p1, "أحمد", self.branch, None, "مقدم", "")          # نص فارغ: يُمسح
        self.assertEqual({x.id: x for x in sv.lookup_list("person", False)}[self.p1].specialty, "")
        self.assertTrue(any("الرتبة" in (a.details or "") for a in sv.list_audit("")))

    # ---- الربط
    def test_add_members_and_no_duplicates(self):
        sv_id = vo.add_member(self.v1, self.p1)
        self.assertTrue(sv_id)
        with self.assertRaises(AppError):
            vo.add_member(self.v1, self.p1)                                               # لا تكرار داخل الطلعة
        vo.add_member(self.v1, self.p2)
        self.assertEqual(sorted(self.member_ids(self.v1)), sorted([self.p1, self.p2]))
        row = [m for m in vo.get_members(self.v1) if m["person_id"] == self.p1][0]
        self.assertEqual((row["name"], row["rank"], row["specialty"], row["branch"]), ("أحمد", "رائد", "ضابط ملاحة", "فرع الملاحة"))

    def test_many_to_many_and_remove_does_not_delete_person(self):
        vo.add_member(self.v1, self.p1); vo.add_member(self.v2, self.p1); vo.add_member(self.v1, self.p2)
        vo.remove_member(self.v1, self.p1)
        self.assertEqual(self.member_ids(self.v1), [self.p2])
        self.assertEqual(self.member_ids(self.v2), [self.p1])                             # طلعة أخرى لم تتأثر
        self.assertIn(self.p1, [p.id for p in sv.lookup_list("person", False)])             # الشخص ما زال في القاعدة
        with self.assertRaises(AppError):
            vo.remove_member(self.v1, self.p1)                                            # غير مضاف أصلًا

    def test_set_members_adds_removes_and_ignores_duplicates_in_input(self):
        vo.set_members(self.v1, [self.p1, self.p2])
        res = vo.set_members(self.v1, [self.p2, self.p3, self.p3])                        # التكرار في القائمة يُتجاهل
        self.assertEqual(res, {"added": 1, "removed": 1})
        self.assertEqual(sorted(self.member_ids(self.v1)), sorted([self.p2, self.p3]))
        self.assertEqual(vo.set_members(self.v1, [self.p2, self.p3]), {"added": 0, "removed": 0})
        vo.set_members(self.v1, [])
        self.assertEqual(self.member_ids(self.v1), [])
        with self.assertRaises(AppError):
            vo.set_members(self.v1, [999999])

    def test_inactive_person_rules(self):
        vo.add_member(self.v1, self.p1)
        sv.lookup_set_active("person", self.p1, False)
        with self.assertRaises(AppError):
            vo.add_member(self.v2, self.p1)                                               # لا يُضاف معطّل جديد
        with self.assertRaises(AppError):
            vo.set_members(self.v2, [self.p1])
        vo.set_members(self.v1, [self.p1, self.p2])                                       # لكن الموجود يبقى إن لم يُزَل
        rows = {m["person_id"]: m for m in vo.get_members(self.v1)}
        self.assertFalse(rows[self.p1]["is_active"])
        self.assertIn(self.p2, rows)

    def test_listing_includes_members_and_follows_person_edits(self):
        vo.set_members(self.v1, [self.p2, self.p1])
        sv.lookup_update("person", self.p1, "أحمد علي", self.branch, None, "عقيد", None)  # تعديل الاسم والرتبة ينعكس بلا نسخ
        rows = {r["id"]: r for r in vo.list_voyages(with_links=True)}
        names = [m["name"] for m in rows[self.v1]["members"]]
        self.assertEqual(names, sorted(names))
        self.assertIn("أحمد علي", names)
        self.assertEqual(rows[self.v2]["members"], [])

    def test_external_crew_list_and_sea_data_untouched(self):
        vo.set_crew_list(self.v1, r"\\server\share\crew.pdf")
        before = vo.get_voyage(self.v1)
        vo.set_members(self.v1, [self.p1, self.p2])
        vo.remove_member(self.v1, self.p1)
        after = vo.get_voyage(self.v1)
        for key in ("crew_list_link", "sea_hours", "nautical_miles", "requirements", "state"):
            self.assertEqual(before[key], after[key], key)
        self.assertEqual(vo.get_voyage(self.v2)["sea_hours"], 5.0)

    def test_deleted_voyage_rejects_changes_and_keeps_history(self):
        vo.add_member(self.v1, self.p1)
        vo.delete_voyage(self.v1)                                                         # حذف ناعم (للمدير)
        with self.assertRaises(AppError):
            vo.add_member(self.v1, self.p2)
        with Session() as s:
            self.assertEqual(s.scalar(select(func.count()).select_from(VoyageMember).where(VoyageMember.voyage_id == self.v1)), 1)

    def test_permissions_and_audit(self):
        vo.add_member(self.v1, self.p1)
        login("viewer")
        self.assertEqual(self.member_ids(self.v1), [self.p1])                             # المشاهد يرى فقط
        for call in (lambda: vo.add_member(self.v1, self.p2), lambda: vo.remove_member(self.v1, self.p1),
                     lambda: vo.set_members(self.v1, [self.p2])):
            with self.assertRaises(PermissionDenied):
                call()
        self.assertEqual(self.member_ids(self.v1), [self.p1])
        login("editor")
        vo.add_member(self.v1, self.p2)
        login("admin")
        vo.remove_member(self.v1, self.p2)
        vo.set_members(self.v1, [self.p3])
        actions = {a.action for a in sv.list_audit("")}
        self.assertTrue({"voyage_member_add", "voyage_member_remove", "voyage_members_set"} <= actions)


if __name__ == "__main__":
    unittest.main()
