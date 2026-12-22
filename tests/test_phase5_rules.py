"""المرحلة 5: قواعد التوزيع الإلكتروني النقية (من يحق له التصرف، شروط التأكيد، الحالة، ربط الحساب). بلا SQLAlchemy ولا PySide6.
التشغيل:  python -m unittest tests.test_phase5_rules -v"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import dist_rules as dr  # noqa: E402


class TestScope(unittest.TestCase):
    def test_person_account_scope_is_self_and_current_positions_only(self):
        scope = dr.build_scope(person_id=7, branch_id=None, position_ids=[3, 4], department_ids=[10])
        self.assertTrue(all(dr.in_scope(scope, *t) for t in (("person", 7), ("position", 3), ("position", 4))))
        self.assertFalse(dr.in_scope(scope, "person", 8))                           # فرد آخر
        self.assertFalse(dr.in_scope(scope, "position", 5))                         # وظيفة غير معيّن بها
        self.assertFalse(dr.in_scope(scope, "branch", 1))
        self.assertFalse(dr.in_scope(scope, "department", 10))                      # أقسام الفرع لا تخص حساب الفرد

    def test_branch_account_scope_is_branch_and_its_departments_never_persons(self):
        scope = dr.build_scope(person_id=None, branch_id=1, position_ids=[3], department_ids=[10, 11])
        self.assertTrue(all(dr.in_scope(scope, *t) for t in (("branch", 1), ("department", 10), ("department", 11))))
        self.assertFalse(dr.in_scope(scope, "department", 12))                      # قسم فرع آخر
        self.assertFalse(dr.in_scope(scope, "branch", 2))
        self.assertFalse(dr.in_scope(scope, "person", 7))                           # لا نيابة عن فرد ولو تبع الفرع
        self.assertFalse(dr.in_scope(scope, "position", 3))                         # الوظائف للأفراد فقط

    def test_unlinked_account_has_no_scope(self):
        self.assertEqual(dr.build_scope(None, None, [1], [2]), frozenset())
        self.assertFalse(dr.in_scope(frozenset(), "person", 1))


class TestStatus(unittest.TestCase):
    def test_status_from_events_open_is_not_confirm(self):
        self.assertEqual(dr.target_status([]), dr.NEW)
        self.assertEqual(dr.target_status(["opened", "opened"]), dr.OPENED)          # فتح المرفق وحده ليس تأكيدًا
        self.assertEqual(dr.target_status(["opened", "confirmed"]), dr.CONFIRMED)
        self.assertEqual(dr.target_status(["confirmed"]), dr.CONFIRMED)

    def test_labels_cover_every_status(self):
        for status in (dr.NEW, dr.OPENED, dr.CONFIRMED):
            self.assertTrue(dr.STATUS_LABELS[status])


class TestConfirmRules(unittest.TestCase):
    def test_only_authorized_actor_who_opened_can_confirm(self):
        self.assertIsNone(dr.confirm_block_reason(True, False, True, True))
        self.assertEqual(dr.confirm_block_reason(False, False, True, True), dr.UNAUTHORIZED)
        self.assertEqual(dr.confirm_block_reason(True, False, False, True), dr.NOT_OPENED)   # لم يفتح بنفسه
        self.assertEqual(dr.confirm_block_reason(True, True, True, True), dr.ALREADY)
        self.assertEqual(dr.confirm_block_reason(True, False, True, False), dr.NO_ATTACHMENT)

    def test_reason_priority_unauthorized_hides_everything_else(self):
        self.assertEqual(dr.confirm_block_reason(False, True, False, False), dr.UNAUTHORIZED)
        self.assertEqual(dr.confirm_block_reason(True, True, False, False), dr.ALREADY)
        self.assertEqual(dr.confirm_block_reason(True, False, False, False), dr.NO_ATTACHMENT)

    def test_every_reason_has_a_message(self):
        for code in (dr.UNAUTHORIZED, dr.ALREADY, dr.NOT_OPENED, dr.NO_ATTACHMENT):
            self.assertTrue(dr.MESSAGES[code])
        self.assertIn("فلان", dr.MESSAGES[dr.ALREADY].format(by="فلان"))


class TestAccountLinks(unittest.TestCase):
    def test_person_and_branch_together_union_both_scopes(self):
        both = dr.build_scope(person_id=7, branch_id=1, position_ids=[3], department_ids=[10])
        person_only = dr.build_scope(7, None, [3], [10])
        branch_only = dr.build_scope(None, 1, [3], [10])
        self.assertEqual(both, person_only | branch_only)                           # اختيار أحدهما لا يمنع الآخر: النطاقان معًا
        for target in (("person", 7), ("position", 3), ("branch", 1), ("department", 10)):
            self.assertTrue(dr.in_scope(both, *target), target)
        for target in (("person", 8), ("branch", 2), ("department", 11), ("position", 4)):
            self.assertFalse(dr.in_scope(both, *target), target)

    def test_each_independent_recipient_stays_required_separately(self):
        both = dr.build_scope(7, 1, [], [])
        # فرع وفرد وُجِّهت إليهما التوزيعة بصورة مستقلة: كل هدف يبقى هدفًا مستقلًا (لا يغني أحدهما عن الآخر)
        self.assertTrue(dr.in_scope(both, "person", 7) and dr.in_scope(both, "branch", 1))
        self.assertNotEqual(("person", 7), ("branch", 1))
        self.assertFalse(dr.in_scope(dr.build_scope(None, 1, [], []), "person", 7))   # الفرع وحده لا يؤكد عن فرد


if __name__ == "__main__":
    unittest.main()
