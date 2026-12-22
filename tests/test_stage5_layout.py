"""المرحلة 5 (التطوير الإضافي): تكيّف الواجهة مع اللاب توب (الشريط العلوي، مركز المتابعة، النسخ الاحتياطي).
- منطق الالتفاف (flowmath) والحراس الثابتة تعمل بلا مكتبات.  - اختبارات المقاسات الفعلية تحتاج PySide6 (+SQLAlchemy للنافذة الرئيسية) وتُتخطّى لو غير مثبتة."""
import ast
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.flowmath import flow_positions  # noqa: E402


def text_of(file: str) -> str:
    return (ROOT / "app" / file).read_text(encoding="utf-8")


def source_of(file: str, name: str) -> str:
    text = text_of(file)
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return ast.get_source_segment(text, node)


class TestFlowMath(unittest.TestCase):
    def test_single_row_when_it_fits(self):
        rects, h = flow_positions([(100, 30)] * 3, 400, 10, 6)
        self.assertEqual(rects, [(0, 0, 100, 30), (110, 0, 100, 30), (220, 0, 100, 30)])
        self.assertEqual(h, 30)

    def test_wraps_and_row_height_is_the_tallest_item(self):
        rects, h = flow_positions([(100, 30), (100, 30), (100, 40)], 250, 10, 5)
        self.assertEqual(rects[2][:2], (0, 35))                       # السطر الثاني تحت الأول (30 + 5)
        self.assertEqual(h, 35 + 40)

    def test_rtl_starts_from_the_right_edge(self):
        rects, _ = flow_positions([(100, 30), (100, 30)], 250, 10, 5, rtl=True)
        self.assertEqual(rects[0][0] + rects[0][2], 250)              # الأول عند الحافة اليمنى
        self.assertEqual(rects[1][0] + rects[1][2], 250 - 110)       # الثاني على يساره بعد الفاصل

    def test_nothing_is_dropped_or_overlapping(self):
        sizes = [(60 + 13 * i, 28 + i % 3) for i in range(17)]
        for width in (180, 320, 640, 1200):
            for rtl in (False, True):
                rects, _ = flow_positions(sizes, width, 8, 6, rtl)
                self.assertEqual(len(rects), len(sizes))
                for i, a in enumerate(rects):
                    for b in rects[i + 1:]:
                        apart = a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]
                        self.assertTrue(apart, (width, a, b))
                    if a[2] <= width:
                        self.assertTrue(0 <= a[0] and a[0] + a[2] <= width, (width, a))

    def test_narrower_width_never_gets_shorter(self):
        sizes = [(120, 34)] * 9
        heights = [flow_positions(sizes, w, 0, 4)[1] for w in (1400, 900, 600, 300)]
        self.assertEqual(heights, sorted(heights))

    def test_empty_and_oversized(self):
        self.assertEqual(flow_positions([], 100), ([], 0))
        self.assertEqual(flow_positions([(300, 20)], 100)[0], [(0, 0, 300, 20)])


class TestStaticGuards(unittest.TestCase):
    def test_flow_layout_used_where_clipping_was_reported(self):
        self.assertIn("FlowLayout(", source_of("ui.py", "SegmentBar"))
        self.assertIn("AccountStrip()", source_of("ui.py", "MainWindow"))        # المرحلة «تصميم الشريط العلوي»: الاقتطاع بتلميح بدل الالتفاف
        self.assertIn("FlowLayout(", source_of("ui_dashboard.py", "PendingPage"))
        self.assertIn("FlowLayout(", source_of("ui_distribution.py", "ElectronicDistributionsPage"))
        self.assertGreaterEqual(source_of("ui.py", "BackupPage").count("FlowLayout("), 3)

    def test_backup_page_scrolls_and_wraps_long_text(self):
        src = source_of("ui.py", "BackupPage")
        self.assertIn("QScrollArea()", src)
        self.assertIn("WrapLongRows", src)
        self.assertGreaterEqual(src.count("setWordWrap(True)"), 5)
        self.assertNotIn("addStretch()\n        bl.addLayout(row2)", src)

    def test_window_fits_small_screens_and_keeps_rtl_and_fonts(self):
        win = source_of("ui.py", "MainWindow")
        self.assertIn("availableGeometry()", win)
        self.assertIn("self.setMinimumSize(900, 560)", win)
        self.assertNotIn("setLayoutDirection(Qt.LayoutDirection.LeftToRight)", source_of("ui.py", "SegmentBar") + source_of("ui_dashboard.py", "PendingPage"))
        style = text_of("ui.py")
        sizes = [int(x) for x in re.findall(r"font-size:\s*(\d+)px", style)]
        self.assertTrue(sizes and min(sizes) >= 9)                       # لا خطوط مصغّرة بشكل مبالغ فيه


try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea, QWidget
    HAVE_QT = True
except Exception:                                              # pragma: no cover
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "يحتاج PySide6")
class TestFlowLayoutWidget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self, n=5, rtl=False):
        from app.ui import FlowLayout
        host = QWidget(); host.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        lay = FlowLayout(host, 0, 8, 6)
        for _ in range(n):
            b = QPushButton("x"); b.setFixedSize(100, 30); lay.addWidget(b)
        return host, lay

    def test_height_for_width_grows_when_narrow(self):
        host, lay = self.build()
        self.assertEqual(lay.heightForWidth(1000), 30)
        self.assertEqual(lay.heightForWidth(250), 3 * 30 + 2 * 6)
        self.assertLessEqual(lay.minimumSize().width(), 100)           # يتقلص حتى أعرض عنصر
        self.assertGreater(lay.sizeHint().width(), 500)                # ويطلب صفًّا واحدًا لو اتسع

    def test_buttons_stay_inside_and_start_from_the_right_in_rtl(self):
        host, lay = self.build(rtl=True)
        host.resize(250, lay.heightForWidth(250)); host.show(); self.app.processEvents()
        buttons = host.findChildren(QPushButton)
        for b in buttons:
            self.assertGreaterEqual(b.x(), 0)
            self.assertLessEqual(b.x() + b.width(), 250)
        self.assertEqual(buttons[0].x() + buttons[0].width(), 250)     # الأول عند اليمين
        host.close()

    def test_segment_bar_wraps_instead_of_forcing_width(self):
        from app.ui import SegmentBar
        bar = SegmentBar([(str(i), f"خيار طويل رقم {i}  (12)") for i in range(9)], "0")
        self.assertLess(bar.minimumSizeHint().width(), 300)
        wide, narrow = bar.layout().heightForWidth(3000), bar.layout().heightForWidth(500)
        self.assertGreater(narrow, wide)


try:
    from tests.test_final3_view_scope import Base3
    from app import services as sv
    HAVE_ALL = HAVE_QT
except Exception:                                              # pragma: no cover
    HAVE_ALL = False
    Base3 = unittest.TestCase


@unittest.skipUnless(HAVE_ALL, "يحتاج SQLAlchemy وPySide6")
class TestWindowSizes(Base3):
    SIZES = ((900, 560), (1100, 650), (1366, 768))

    def window(self):
        from unittest import mock
        from app import ui
        self.login("u_p1")
        with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
            return ui.MainWindow()

    def test_topbar_items_stay_inside_the_window_at_each_size(self):
        win = self.window()
        for w, h in self.SIZES:
            win.resize(w, h); win.show(); self.app.processEvents()
            from PySide6.QtWidgets import QFrame
            bar = win.findChild(QFrame, "topbar")
            for name in ("account_chip", "scope", "bell"):
                widget = getattr(win, name)
                left = widget.mapTo(bar, widget.rect().topLeft()).x()
                right = widget.mapTo(bar, widget.rect().topRight()).x()
                self.assertGreaterEqual(left, 0, (name, w))
                self.assertLessEqual(right, bar.width(), (name, w))
            self.assertLessEqual(win.width(), max(w, win.minimumSizeHint().width()))
        win.close()

    def test_follow_up_backup_and_distribution_pages_fit_the_minimum_window(self):
        from app.ui import BackupPage
        from app.ui_dashboard import PendingPage
        from app.ui_distribution import ElectronicDistributionsPage
        self.login("admin")
        limit = 900 - 230                                                # أصغر نافذة مسموحة ناقص القائمة الجانبية
        for page in (PendingPage(), BackupPage(), ElectronicDistributionsPage()):
            self.assertLessEqual(page.minimumSizeHint().width(), limit, type(page).__name__)

    def test_backup_page_has_vertical_scroll_and_no_horizontal(self):
        from app.ui import BackupPage
        self.login("admin")
        page = BackupPage()
        scroll = page.findChild(QScrollArea)
        self.assertIsNotNone(scroll)
        self.assertEqual(scroll.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)


if __name__ == "__main__":
    unittest.main()
