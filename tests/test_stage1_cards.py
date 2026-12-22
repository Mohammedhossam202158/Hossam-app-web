"""المرحلة 1 (التطوير الإضافي): توحيد شكل كروت التوزيعات الإلكترونية (الصفحة المستقلة + «الكل» في مركز المتابعة) على نمط بطاقات
الردود والعروض والطلعات، وبقاء تأكيد الاطلاع على نطاق الحساب الفعلي لا على نطاق العرض.
- الاختبارات الثابتة تعمل بلا مكتبات.  - اختبارات الواجهة تحتاج PySide6 (offscreen) وتُتخطّى لو غير مثبتة."""
import ast
import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def source_of(file: str, name: str, cls: str | None = None) -> str:
    text = (ROOT / "app" / file).read_text(encoding="utf-8")
    tree = ast.parse(text)
    scope = tree.body
    if cls:
        scope = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls).body
    node = next(n for n in scope if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return ast.get_source_segment(text, node)


class TestStaticGuards(unittest.TestCase):
    def test_shared_card_components_exist(self):
        for name in ("style_pcard", "pill", "overall_state"):
            self.assertIn(f"def {name}(", (ROOT / "app" / "ui_distribution.py").read_text(encoding="utf-8"))

    def test_group_card_uses_pcard_style_and_has_no_progress_bar(self):
        src = source_of("ui_distribution.py", "DistributionGroupCard")
        self.assertIn("style_pcard(", src)
        self.assertNotIn("distGroup", src)
        self.assertNotIn("QProgressBar", src)                 # تقليل ارتفاع الكارت: النسبة نص في سطر المؤشرات

    def test_all_tab_card_reuses_the_same_components(self):
        src = source_of("ui_dashboard.py", "_dist_card", "PendingPage")
        self.assertIn("style_pcard(", src)
        self.assertIn("pill(", src)
        self.assertIn("KIND_STYLE", src)
        self.assertNotIn("#dc2626", src)                      # لا لون خاص بالكارت: اللون من status_style

    def test_confirmation_does_not_depend_on_view_scope(self):
        for fn in ("confirm_distribution", "_scope", "note_open", "open_distribution_attachment"):
            src = source_of("distribution.py", fn)
            self.assertNotIn("view_mode", src, fn)
            self.assertNotIn("viewscope", src, fn)
            self.assertNotIn("_visible_scope", src, fn)

    def test_confirm_button_enabled_only_by_service_flag(self):
        src = source_of("ui_distribution.py", "_update_buttons", "DistributionGroupCard")
        self.assertIn('r["can_confirm"]', src)                # الواجهة تعرض فقط ما حسبته الخدمة (can_confirm)


try:
    from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QPushButton
    HAVE_QT = True
except Exception:                                             # pragma: no cover
    HAVE_QT = False


def _row(state: str, name: str, can_confirm: bool = False) -> dict:
    from app import dist_rules
    return {"state": state, "late": False, "state_label": state, "cancelled_at": None, "target_label": "الضابط", "target_name": name,
            "distributed_at": datetime(2026, 1, 1, 9, 0), "opened_at": None, "opened_by": "", "confirmed_at": None, "confirmed_by": "",
            "confirmed_account": "", "waiting_for": None, "has_attachments": True, "can_confirm": can_confirm, "mine": can_confirm,
            "kind": "correspondence", "record_id": 1, "target_type": "person", "target_id": 1, "title": "عنوان"}


@unittest.skipUnless(HAVE_QT, "يحتاج PySide6")
class TestCardsOffscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def group(self, states):
        from app import dist_rules
        rows = [_row(s, n) for s, n in states]
        return {"kind": "correspondence", "record_id": 1, "number": "F1", "title": "عنوان", "rtype": "وارد", "rows": rows,
                "stats": dist_rules.group_stats(rows)}

    def texts(self, widget):
        return " | ".join(label.text() for label in widget.findChildren(QLabel))

    def test_group_card_is_compact_and_matches_pcard_style(self):
        from app import dist_rules
        from app.ui_distribution import DistributionGroupCard
        card = DistributionGroupCard(self.group([(dist_rules.CONFIRMED, "أحمد"), (dist_rules.OPENED, "كمال"), (dist_rules.NEW, "سامي")]))
        self.assertEqual(card.objectName(), "pcard")
        self.assertEqual(card.findChildren(QProgressBar), [])
        texts = self.texts(card)
        for needle in ("3 مستلم", "بانتظار التأكيد (2)", "أكّدوا الاطلاع: 1 / 3", "فتحوا ولم يؤكدوا: 1", "لم يفتحوا المرفق: 1"):
            self.assertIn(needle, texts)
        self.assertTrue(card.body.isHidden())                 # التفاصيل مخفية حتى يُفتح الكارت
        card.toggle.setChecked(True)
        self.assertFalse(card.body.isHidden())
        self.assertEqual(card.table.rowCount(), 3)
        self.assertIn("كمال", self.texts(card.body))          # أسماء من لم يؤكد في التفاصيل

    def test_fully_confirmed_card_shows_done_state(self):
        from app import dist_rules
        from app.ui_distribution import DistributionGroupCard
        card = DistributionGroupCard(self.group([(dist_rules.CONFIRMED, "أحمد")]))
        self.assertIn("تم تأكيد الاطلاع", self.texts(card))
        self.assertNotIn("بانتظار التأكيد", self.texts(card))

    def test_confirm_button_follows_service_flag_not_view_mode(self):
        from app import dist_rules
        from app.ui_distribution import DistributionGroupCard
        card = DistributionGroupCard(self.group([(dist_rules.OPENED, "كمال")]), expanded=True)
        card.table.selectRow(0)
        self.assertFalse(card.btn_confirm.isEnabled())        # can_confirm=False (ليس هدف حسابه) ولو عُرضت كل البيانات

    def test_all_tab_card_uses_same_style_and_keeps_navigation(self):
        from app.ui_dashboard import PendingPage
        got = []
        fake = SimpleNamespace(open_distribution=SimpleNamespace(emit=lambda k, n: got.append((k, n))))
        row = {"kind": "signal", "kind_label": "إشارة", "number": "S1", "title": "عنوان", "waiting_for": None, "distributed_at": datetime(2026, 1, 1),
               "reason": "لم يُفتح المرفق ولم يُؤكَّد الاطلاع: 1", "recipients": [{"target_label": "الضابط", "target_name": "كمال"}]}
        card = PendingPage._dist_card(fake, row)
        self.assertEqual(card.objectName(), "pcard")
        texts = self.texts(card)
        for needle in ("إشارة", "رقم S1", "كمال", "سبب الظهور", "بانتظار التأكيد", "1 مستلم"):
            self.assertIn(needle, texts)
        next(b for b in card.findChildren(QPushButton) if "التوزيعات الإلكترونية" in b.text()).click()
        self.assertEqual(got, [("signal", "S1")])


if __name__ == "__main__":
    unittest.main()
