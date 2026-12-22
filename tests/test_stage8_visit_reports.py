"""المرحلة 8: عمل إضافي كهدف للزيارة، مسؤول تقرير النجاح (فرع/قسم/شخص/عمل إضافي)، تنبيه «انتهت بلا تقرير» لحسابات الجهة المسؤولة، واختفاؤه بعد التقرير."""
import os
import sqlite3
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel
    from tests.test_final3_view_scope import ATT, Base3, rec
    from app import clock, migrations, services as sv, viewscope, visits as vs
    from app.security import AppError
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


class TestMigration25(unittest.TestCase):
    @unittest.skipUnless(HAVE, "يحتاج المشروع")
    def test_only_adds_nullable_columns_and_keeps_rows(self):
        self.assertEqual(migrations.LATEST, 25)
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, subject TEXT)")
        conn.execute("INSERT INTO visits (subject) VALUES ('قديمة')")
        for stmt in migrations.STEPS[25]:
            conn.execute(stmt)
        self.assertEqual(conn.execute("SELECT subject, report_owner_type, report_owner_id FROM visits").fetchall(), [("قديمة", None, None)])
        self.assertTrue(all(s.startswith("ALTER TABLE visits ADD COLUMN") for s in migrations.STEPS[25]))


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestVisitReportOwner(Base3):
    def setUp(self):
        super().setUp()
        self.company = sv.lookup_add("company", "شركة س")
        self.today = clock.now().date()

    def visit(self, owner=None, targets=None, days_ago=5, **extra):
        data = {"company_id": self.company, "subject": "زيارة اختبار", "start_date": self.today - timedelta(days=days_ago + 1),
                "end_date": self.today - timedelta(days=days_ago), "is_general": False}
        data.update(extra)
        if owner:
            data["report_owner_type"], data["report_owner_id"] = owner
        return vs.save_visit(data, None, targets or {"position": [self.pos], "branch": [self.b2]})

    def notices(self, user):
        self.login(user, "mine")
        vs.generate_notices(self.today)
        return [n for n in sv.notifications() if n["kind"] == "visit"]

    def test_position_target_and_each_owner_type(self):
        for owner, label in ((("position", self.pos), "العمل الإضافي"), (("branch", self.b2), "الفرع"),
                             (("person", self.p1), "الضابط"), (("department", self.d1), "القسم")):
            vid = self.visit(owner, {"position": [self.pos], "branch": [self.b2], "person": [self.p1], "department": [self.d1]})
            d = vs.get_visit(vid)
            self.assertEqual((d["report_owner"]["type"], d["report_owner"]["id"]), owner)
            self.assertTrue(d["report_owner_text"].startswith(label), d["report_owner_text"])
            self.assertIn("العمل الإضافي: رئيس الشعبة", d["scope"])

    def test_owner_must_belong_to_visit(self):
        with self.assertRaises(AppError):
            self.visit(("person", self.p3), {"branch": [self.b1]})
        vid = self.visit(("person", self.p3), {"branch": [self.b1]}, responsible_person_id=self.p3)       # المسؤول عن الزيارة مقبول
        self.assertEqual(vs.get_visit(vid)["report_owner"]["id"], self.p3)

    def test_legacy_visits_unchanged(self):
        vid = self.visit()
        d = vs.get_visit(vid)
        self.assertIsNone(d["report_owner"]); self.assertEqual(d["report_owner_text"], "غير محدد")
        vs.save_visit({"company_id": self.company, "subject": "تعديل", "start_date": d["start_date"], "end_date": d["end_date"]},
                      vid, {"branch": [self.b2]})                                                       # حفظ بلا مفاتيح المسؤول لا يغيّره
        self.assertIsNone(vs.get_visit(vid)["report_owner"])
        vid2 = self.visit(("branch", self.b2), {"branch": [self.b2]})
        with self.assertRaises(AppError):                                                               # إزالة جهة المسؤول بلا تعديل المسؤول
            vs.save_visit({"company_id": self.company, "subject": "س", "start_date": self.today - timedelta(days=9),
                           "end_date": self.today - timedelta(days=8)}, vid2, {"branch": [self.b1]})

    def test_alert_reaches_owner_accounts_and_vanishes_after_report(self):
        vid = self.visit(("position", self.pos), {"position": [self.pos]})
        mine = self.notices("u_p1")                                  # أحمد يشغل العمل الإضافي
        self.assertEqual([n["record_id"] for n in mine], [vid])
        self.assertIn("مسؤول التقرير: العمل الإضافي: رئيس الشعبة", mine[0]["text"])
        self.assertEqual(self.notices("u_b2"), [])                   # حساب فرع آخر لا يتأثر (نطاق العرض)
        self.login("admin")
        r = sv.save(rec(number="OUT1", date=self.today, type="صادر"), None, ATT, [], "correspondence")
        vs.link_record(vid, "correspondence", r, vs.ROLE_REPORT)
        self.assertEqual(self.notices("u_p1"), [])                   # اختفى تلقائيًا بعد تسجيل التقرير
        self.assertTrue(vs.get_visit(vid)["has_report"])
        self.login("admin")
        vs.unlink_record(vid, "correspondence", r, vs.ROLE_REPORT)
        self.assertEqual(len(self.notices("u_p1")), 1)               # وعاد لو فُكّ الربط

    def test_scope_includes_owner_and_position_targets(self):
        vid = self.visit(("position", self.pos), {"position": [self.pos]})
        self.login("u_p1", "mine")
        self.assertIn(vid, viewscope.related_for_current()["visit"])
        self.assertIn(vid, [v["id"] for v in vs.list_visits(scoped=True)])
        self.login("u_b2", "mine")
        self.assertNotIn(vid, [v["id"] for v in vs.list_visits(scoped=True)])
        self.login("u_b2", "all")
        self.assertIn(vid, [v["id"] for v in vs.list_visits(scoped=True)])

    def test_ui_dialog_owner_choices_and_card(self):
        from app.ui_visits import VisitDialog, VisitsPage
        vid = self.visit(("position", self.pos), {"position": [self.pos], "branch": [self.b2]})
        dlg = VisitDialog(None, vid)
        texts = [dlg.owner.itemText(i) for i in range(dlg.owner.count())]
        self.assertIn("العمل الإضافي: رئيس الشعبة", texts); self.assertIn("الفرع: فرع 2", texts)
        self.assertEqual(dlg.owner.currentData(), f"position:{self.pos}")
        dlg.branches.set_value([self.b1])                             # إزالة فرع غير المسؤول لا تمس المسؤول
        self.assertEqual(dlg.owner.currentData(), f"position:{self.pos}")
        dlg.positions.set_value([])                                   # إزالة جهة المسؤول تُفرّغ الاختيار
        self.assertIsNone(dlg.owner.currentData())
        dlg.positions.set_value([self.pos]); dlg.owner.setCurrentIndex(dlg.owner.findData(f"position:{self.pos}"))
        dlg.save()
        self.assertEqual(vs.get_visit(vid)["report_owner"]["type"], "position")
        page = VisitsPage(); page.refresh()
        text = " | ".join(l.text() for l in page._card(vs.get_visit(vid)).findChildren(QLabel))
        self.assertIn("مسؤول التقرير: العمل الإضافي: رئيس الشعبة", text)
        self.assertIn("تقرير النجاح: لم يُسجَّل", text)


if __name__ == "__main__":
    unittest.main()
