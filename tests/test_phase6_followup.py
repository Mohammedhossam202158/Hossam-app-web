"""المرحلة 6: مركز المتابعة — حالات واضحة بالنص واللون (أحمر للمتأخر وكهرماني للمعلّق وأخضر للمنجز فقط)، عرض مناسب للاب توب، وقسم موحّد للزيارات."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def src(name: str) -> str:
    return (ROOT / "app" / name).read_text(encoding="utf-8")


class TestPhase6Static(unittest.TestCase):
    def test_unified_visits_section(self):
        dash = src("ui_dashboard.py")
        self.assertIn('("visits", "🏢  زيارات تحتاج تقريرًا / متابعة")', dash)
        self.assertIn("vs.needs_followup(v)", dash)
        self.assertIn("self._show_visits(follow_visits)", dash)

    def test_no_horizontal_scroll_and_tight_layout(self):
        dash = src("ui_dashboard.py")
        self.assertIn("ScrollBarAlwaysOff", dash)
        self.assertIn("layout.setContentsMargins(16, 8, 16, 6)", dash)

    def test_pending_items_never_green(self):
        dash = src("ui_dashboard.py")
        card = dash[dash.index("    def _card(self, g: dict)"):dash.index("    LATE_RED, PENDING_AMBER")]
        self.assertNotIn("#15803d", card)                       # شريط الكارت المعلّق لا يكون أخضر
        row = dash[dash.index("    def _row(self, it: dict)"):dash.index("    def _reply(self")]
        self.assertNotIn("#15803d", row)
        self.assertIn("لم يتم الرد", row)
        self.assertIn("لم يتم الاطلاع", row)
        self.assertIn("تم الرد", dash[dash.index("    def _done_card"):dash.index("    def _card(self, g: dict)")])


try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT = True
except Exception:                                                # pragma: no cover
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "يحتاج PySide6")
class TestRowsOffscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def fake_page(self):
        from app.ui_dashboard import PendingPage as P
        page = SimpleNamespace(_bucket=P._bucket, _age=P._age, LATE_RED=P.LATE_RED, PENDING_AMBER=P.PENDING_AMBER, DONE_GREEN=P.DONE_GREEN,
                               _reply=lambda i: None, _present=lambda i: None, _open=lambda i: None)
        page._is_late = lambda it: P._is_late(page, it)
        return P, page

    def item(self, category, state, days):
        return {"category": category, "target": "فرع: الملاحة", "state": state, "since": datetime.now() - timedelta(days=days),
                "overdue": f"{days} يوم", "task_id": 1}

    def labels(self, layout):
        out = []
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if isinstance(w, QLabel):
                out.append(w)
        return out

    def test_late_reply_is_red_with_explicit_text(self):
        from app import workflow
        P, page = self.fake_page()
        status = self.labels(P._row(page, self.item("الرد", workflow.OVERDUE, 1)))[-1]
        self.assertIn("لم يتم الرد", status.text())
        self.assertIn(P.LATE_RED, status.styleSheet())
        self.assertNotIn("#15803d", status.styleSheet())

    def test_pending_not_late_is_amber_not_green_and_present_text(self):
        from app import workflow
        P, page = self.fake_page()
        status = self.labels(P._row(page, self.item("العرض", workflow.PENDING if hasattr(workflow, "PENDING") else "pending", 1)))[-1]
        self.assertIn("لم يتم الاطلاع", status.text())
        self.assertIn(P.PENDING_AMBER, status.styleSheet())
        self.assertNotIn("#15803d", status.styleSheet())


if __name__ == "__main__":
    unittest.main()
