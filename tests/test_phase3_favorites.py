"""المرحلة 3: المفضلة («مهم للغاية»): علاقات مستقلة لكل حساب، قواعد الظهور (القائد/نفس الفرع/نفس العمل الإضافي)، الفلتر، وعدم تغيير السجل."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from sqlalchemy import text
    from tests.test_final3_view_scope import ATT, PW, Base3, rec
    from app import favorites, reports, services as sv, viewscope
    from app.database import Session
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


class TestPhase3Static(unittest.TestCase):
    def test_migration_and_model(self):
        mig = (ROOT / "app" / "migrations.py").read_text(encoding="utf-8")
        self.assertIn("LATEST = 28", mig)
        self.assertIn("ALTER TABLE users ADD COLUMN is_commander", mig)
        db = (ROOT / "app" / "database.py").read_text(encoding="utf-8")
        self.assertIn('__tablename__ = "record_favorites"', db)
        self.assertIn('UniqueConstraint("kind", "record_id", "user_id")', db)

    def test_ui_wiring(self):
        ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        for needle in ("favorites.marks_for", "favorites.set_favorite", "btn_fav", "favorites_only=bool(self.favorite.currentData())"):
            self.assertIn(needle, ui, needle)


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestFavorites(Base3):
    def setUp(self):
        super().setUp()
        self.p4 = sv.lookup_add("person", "سامي", self.b2, in_both=True)
        sv.set_position_holders(self.pos, [self.p1, self.p4])
        sv.create_user("u_b1", "حساب فرع 1", PW, "viewer", branch_id=self.b1)                 # نفس فرع u_p1
        sv.create_user("u_p4", "حساب سامي", PW, "viewer", person_id=self.p4)                  # يشارك u_p1 العمل الإضافي فقط
        self.login("admin")
        with Session() as s, s.begin():
            s.execute(text("UPDATE users SET is_commander = 1 WHERE username = 'editor1'"))
        self.rid = sv.save(rec("وارد", number="F-1", title="مهمة جدًا"), None, ATT, [], "correspondence")

    def marks(self, user, mode="mine", rid=None):
        self.login(user, mode)
        return favorites.marks_for("correspondence", [rid or self.rid]).get(rid or self.rid, [])

    def mark(self, user):
        self.login(user)
        favorites.set_favorite("correspondence", self.rid, True)

    def test_toggle_own_mark_without_changing_record(self):
        before = sv.get(self.rid, "correspondence").updated_at
        self.mark("u_p1")
        self.assertTrue(favorites.is_marked_by_me("correspondence", self.rid))
        favorites.set_favorite("correspondence", self.rid, True)                         # مرتان = علامة واحدة
        self.assertEqual(len(self.marks("u_p1")), 1)
        self.assertEqual(sv.get(self.rid, "correspondence").updated_at, before)
        self.login("u_p1"); self.assertFalse(favorites.toggle("correspondence", self.rid))
        self.assertEqual(self.marks("u_p1"), [])

    def test_regular_account_mark_visible_to_same_branch_and_same_position_only(self):
        self.mark("u_p1")
        self.assertEqual([m["label"] for m in self.marks("u_b1")], ["حساب أحمد"])        # نفس الفرع
        self.assertEqual(len(self.marks("u_p4")), 1)                                      # نفس العمل الإضافي
        for other in ("u_b2", "viewer1", "u_p3"):
            self.assertEqual(self.marks(other), [], other)                                 # غير مرتبط: لا تظهر
            self.assertEqual(self.marks(other, "all"), [], other)                          # وليست عامة حتى في «عرض الكل»

    def test_commander_mark_visible_to_everyone_in_view_all_only(self):
        self.mark("editor1")
        for other in ("viewer1", "u_b2", "u_p3", "u_p1"):
            m = self.marks(other, "all")
            self.assertEqual(len(m), 1, other)
            self.assertTrue(m[0]["commander"])
            self.assertIsNotNone(m[0]["at"])                                                # تاريخ ووقت الوضع محفوظ
        self.assertEqual(self.marks("viewer1", "mine"), [])                                # غير مرتبط في «ما يخص حسابي فقط»

    def test_marks_are_independent_per_account(self):
        self.mark("u_p1"); self.mark("u_b1")
        self.login("u_b1"); favorites.set_favorite("correspondence", self.rid, False)
        self.assertEqual([m["label"] for m in self.marks("u_p1")], ["حساب أحمد"])           # إزالة شخص لا تلغي علامة آخر
        self.login("u_b1")
        self.assertFalse(favorites.is_marked_by_me("correspondence", self.rid))

    def test_favorites_filter_uses_visible_marks_on_all_data(self):
        other = sv.save(rec("صادر", number="F-2", title="عادية"), None, ATT, [], "correspondence")
        self.mark("u_p1")
        self.login("u_b1")
        got = reports.search_records(reports.Filters(favorites_only=True), "correspondence", "date_desc", 50, 0)
        self.assertEqual([r.id for r in got.rows], [self.rid])
        self.login("viewer1")
        got = reports.search_records(reports.Filters(favorites_only=True), "correspondence", "date_desc", 50, 0)
        self.assertEqual(got.rows, [])
        self.assertNotEqual(other, self.rid)


if __name__ == "__main__":
    unittest.main()
