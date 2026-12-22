"""المرحلة 5: التوزيعات الإلكترونية — فتح المرفق من الكارت وتسجيل الاطلاع تلقائيًا بعد نجاحه فقط، إتمام المتابعة بواسطة شخص واحد من الفرع/العمل،
الأحدث أولًا، الإحصائيات الثلاث، التوزيعات الثابتة، وبطاقات لوحة المعلومات."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from sqlalchemy import select
    from tests.test_final3_view_scope import ATT, PW, Base3, rec
    from app import distribution as dist, services as sv
    from app.database import DistributionEvent, Session
    from app.security import AppError, PermissionDenied
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


def src(name: str) -> str:
    return (ROOT / "app" / name).read_text(encoding="utf-8")


class TestPhase5Static(unittest.TestCase):
    def test_card_click_flow_and_three_stats(self):
        ui = src("ui_distribution.py")
        self.assertIn("distribution.open_and_confirm(kind, rid)", ui)
        self.assertIn("self.head.clicked.connect(self.open_from_card)", ui)
        self.assertIn('("pending", "متأخر (لم يتم الاطلاع)"', ui)
        self.assertIn('self.btn_confirm.setVisible(False)', ui)                   # لا زر تأكيد منفصل في المسار الجديد

    def test_newest_distribution_first(self):
        self.assertIn('-(g["latest"].timestamp() if g["latest"] else 0), -g["record_id"]', src("distribution.py"))

    def test_open_and_confirm_confirms_only_after_successful_open(self):
        body = src("distribution.py")
        body = body[body.index("def open_and_confirm"):body.index("def confirm_distribution")]
        self.assertLess(body.index("_open_target(att)"), body.index("confirm_distribution(kind, record_id, tt, tid)"))

    def test_fixed_targets_wiring(self):
        ui = src("ui.py")
        self.assertIn("sv.get_fixed_targets()", ui)
        self.assertIn("class FixedTargetsDialog", ui)
        self.assertIn("fixed_distribution_targets", src("database.py"))

    def test_dashboard_attention_cards(self):
        dash = src("ui_dashboard.py")
        self.assertIn('"dist_late"', dash)
        self.assertIn('"task_pending"', dash)
        overview = dash[dash.index("def _overview"):dash.index("def _records_section")]
        self.assertNotIn('"visit_followup"', overview)                            # بطاقة زيارات المتابعة المكررة أُزيلت


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestOpenAndConfirm(Base3):
    def setUp(self):
        super().setUp()
        self.p4 = sv.lookup_add("person", "سامي", self.b2, in_both=True)
        sv.set_position_holders(self.pos, [self.p1, self.p4])
        sv.create_user("u_b1", "حساب فرع 1", PW, "viewer", branch_id=self.b1)
        sv.create_user("u_b1b", "حساب فرع 1 ب", PW, "viewer", branch_id=self.b1)
        sv.create_user("u_p4", "حساب سامي", PW, "viewer", person_id=self.p4)
        self.login("admin")

    def opener(self, ok=True):
        def fake(att):
            if not ok:
                raise AppError("تعذّر فتح المرفق")
            sv._note_attachment_opened(att)
        return mock.patch.object(dist, "_open_target", fake)

    def events(self, rid):
        with Session() as s:
            return [(e.event, e.target_type, e.username) for e in s.scalars(select(DistributionEvent).where(DistributionEvent.record_id == rid).order_by(DistributionEvent.id))]

    def test_click_opens_then_confirms_all_my_targets(self):
        rid = sv.save(rec(number="P5-1"), None, ATT, [], "correspondence", targets={"person": [self.p1], "position": [self.pos]})
        self.login("u_p1")
        with self.opener():
            res = dist.open_and_confirm("correspondence", rid)
        self.assertEqual(len(res["confirmed"]), 2)
        self.assertEqual([e for e in self.events(rid) if e[0] == "confirmed"].__len__(), 2)
        with self.opener():
            again = dist.open_and_confirm("correspondence", rid)                      # ثانية: لا تأكيد مكرر
        self.assertTrue(again["already"])
        self.assertEqual(len([e for e in self.events(rid) if e[0] == "confirmed"]), 2)

    def test_failed_open_records_nothing(self):
        rid = sv.save(rec(number="P5-2"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        self.login("u_p1")
        with self.opener(ok=False):
            with self.assertRaises(AppError):
                dist.open_and_confirm("correspondence", rid)
        self.assertEqual(self.events(rid), [])

    def test_cannot_confirm_for_someone_else(self):
        rid = sv.save(rec(number="P5-3"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        self.login("u_b2")
        with self.opener(), self.assertRaises(PermissionDenied):
            dist.open_and_confirm("correspondence", rid)
        self.assertEqual(self.events(rid), [])

    def test_one_branch_account_completes_for_the_whole_branch(self):
        rid = sv.save(rec(number="P5-4"), None, ATT, [], "correspondence", targets={"branch": [self.b1]})
        self.login("u_b1")
        with self.opener():
            dist.open_and_confirm("correspondence", rid)
        self.login("u_b1b")                                                           # حساب آخر في نفس الفرع
        row = next(r for g in dist.electronic_page()["groups"] for r in g["rows"] if g["number"] == "P5-4")
        self.assertEqual(row["state"], "confirmed")
        self.assertFalse(row["can_confirm"])
        before = len(self.events(rid))
        with self.opener():
            res = dist.open_and_confirm("correspondence", rid)
        self.assertTrue(res["already"])
        self.assertEqual([e for e in self.events(rid) if e[0] == "confirmed"], [e for e in self.events(rid)[:before] if e[0] == "confirmed"])

    def test_one_position_holder_completes_for_the_position(self):
        rid = sv.save(rec(number="P5-5"), None, ATT, [], "correspondence", targets={"position": [self.pos]})
        self.login("u_p1")
        with self.opener():
            dist.open_and_confirm("correspondence", rid)
        self.login("u_p4")
        row = next(r for g in dist.electronic_page()["groups"] for r in g["rows"] if g["number"] == "P5-5")
        self.assertEqual(row["state"], "confirmed")

    def test_newest_distribution_first(self):
        first = sv.save(rec(number="OLD"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        second = sv.save(rec(number="NEW"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        self.login("u_p1")
        self.assertEqual([g["number"] for g in dist.electronic_page()["groups"]], ["NEW", "OLD"])
        self.assertNotEqual(first, second)


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestFixedTargets(Base3):
    def test_set_get_permissions_and_inactive_skipped(self):
        self.login("admin")
        sv.set_fixed_targets({"branch": [self.b1], "position": [self.pos], "person": [self.p1]})
        got = sv.get_fixed_targets()
        self.assertEqual((got["branch"], got["position"], got["person"]), ([self.b1], [self.pos], [self.p1]))
        self.login("viewer1")
        with self.assertRaises(PermissionDenied):
            sv.set_fixed_targets({"branch": []})
        self.login("admin")
        sv.lookup_set_active("person", self.p1, False)
        self.assertEqual(sv.get_fixed_targets()["person"], [])                       # المعطَّل لا يُحدَّد تلقائيًا
        self.assertEqual(sv.get_fixed_targets(active_only=False)["person"], [self.p1])   # لكنه محفوظ

    def test_new_record_dialog_preselects_fixed_only_for_new_records(self):
        from app.ui import CorrespondenceDialog
        self.login("admin")
        sv.set_fixed_targets({"branch": [self.b1], "position": [self.pos], "person": []})
        new = CorrespondenceDialog(None)
        self.assertEqual((new.branches.value(), new.positions.value(), new.officers.value()), ([self.b1], [self.pos], []))
        rid = sv.save(rec(number="X1"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        old = CorrespondenceDialog(None, rid)
        self.assertEqual(old.positions.value(), [])                                    # السجل القائم لا يتأثر
        self.assertEqual(old.officers.value(), [self.p1])


if __name__ == "__main__":
    unittest.main()
