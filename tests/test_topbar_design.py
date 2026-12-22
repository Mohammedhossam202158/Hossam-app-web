"""تصميم الشريط العلوي (واجهة فقط): الترتيب يمين←يسار، تعدد الأعمال الإضافية، الحساب غير المرتبط، نطاق العرض في سطر مستقل بالمنتصف، وبقاء وظائف الإشعارات ونطاق العرض."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame
    from tests.test_final3_view_scope import PW, Base3
    from app import services as sv, ui, viewscope
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestTopBar(Base3):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)       # كما في main.py

    @classmethod
    def tearDownClass(cls):
        cls.app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    def window(self, user, width=1366):
        self.login(user)
        with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
            win = ui.MainWindow()
        win.resize(width, 600); win.show(); self.app.processEvents()
        self.addCleanup(win.close)
        return win

    @staticmethod
    def x(win, widget):
        bar = win.findChild(QFrame, "topbar")
        return widget.mapTo(bar, widget.rect().center()).x()

    def many_positions(self, n=6):
        person = sv.lookup_add("person", "عبد الرحمن محمد عبد العزيز السيد الشناوي", self.b1, rank="عقيد", in_both=True)
        names = [f"عمل إضافي رقم {i} بوصف طويل نسبيًا" for i in range(n)]
        for name in names:
            sv.set_position_holders(sv.lookup_add("position", name), [person])
        sv.create_user("u_many", "حساب باسم طويل جدًا جدًا للاختبار فقط", PW, "editor", person_id=person, branch_id=self.b1)
        return names

    def test_order_right_to_left_and_scope_row_centered(self):
        win = self.window("u_p1")
        s = win.account_strip
        xs = [self.x(win, w) for w in (s.account, s.person, s.branch, s.positions, win.bell)]
        self.assertEqual(xs, sorted(xs, reverse=True), xs)                 # الحساب أقصى اليمين والإشعارات أقصى اليسار
        bar = win.findChild(QFrame, "topbar")
        scope_box = win.scope.parentWidget()
        self.assertGreater(scope_box.mapTo(bar, scope_box.rect().topLeft()).y(), win.bell.mapTo(bar, win.bell.rect().bottomLeft()).y() - 2)
        self.assertAlmostEqual(self.x(win, scope_box), bar.width() / 2, delta=3)

    def test_account_card_content_and_role(self):
        win = self.window("u_p1")
        text = win.account_strip.all_text()
        for needle in ("حساب أحمد", "u_p1", "مشاهد", "رائد / أحمد", "فرع 1", "رئيس الشعبة"):
            self.assertIn(needle, text)
        self.assertEqual(win.account_strip.account.role.toolTip(), "مشاهد")
        self.assertLessEqual(win.account_strip.account.height(), 34)

    def test_many_positions_all_shown_fully_without_plus_or_tooltip(self):
        self.login("admin")
        names = self.many_positions(6)
        win = self.window("u_many")
        card = win.account_strip.positions
        self.assertEqual(sorted(card.names), sorted(names))
        shown = [c.text() for c in card.chips]
        for n in names:
            self.assertIn(n, shown)                                                  # كل عمل إضافي ظاهر كاملًا كعنصر مستقل
        self.assertFalse(any(t.startswith("+") for t in shown))                      # لا اختصار +N
        self.assertLessEqual(card.geometry().right(), win.account_strip.width())

    def test_unlinked_account_is_muted_with_warning(self):
        win = self.window("editor1")
        text = win.account_strip.all_text()
        self.assertEqual(text.count("غير مرتبط"), 2)
        self.assertIn("لا يوجد", " ".join(c.text() for c in win.account_strip.positions.chips))
        self.assertFalse(win.account_warn.isHidden())
        with mock.patch.object(ui, "info") as m:
            win.account_warn.click()
        m.assert_called_once()

    def test_everything_inside_topbar_at_narrow_and_wide_sizes(self):
        self.many_positions(5)
        for user in ("u_many", "editor1", "u_p1"):
            for w in (900, 1100, 1920):
                win = self.window(user, w)
                bar = win.findChild(QFrame, "topbar")
                self.assertLessEqual(bar.minimumSizeHint().width(), max(w - 230, 0) + 8, (user, w))
                for widget in (win.account_strip.account, win.account_strip.positions, win.scope, win.bell):
                    left = widget.mapTo(bar, widget.rect().topLeft()).x(); right = widget.mapTo(bar, widget.rect().topRight()).x()
                    self.assertGreaterEqual(left, 0, (user, w)); self.assertLessEqual(right, bar.width(), (user, w))
                win.close()

    def test_scope_buttons_and_persistence_unchanged(self):
        win = self.window("u_p1")
        self.assertEqual(win.scope.mode(), "mine")
        win.scope.bar.buttons["all"].click()
        self.assertEqual(viewscope.get_mode(), "all")
        self.assertEqual(win.scope.mode(), "all")
        win.scope.bar.buttons["mine"].click()
        self.assertEqual(viewscope.get_mode(), "mine")
        win2 = self.window("u_p1")                                                      # الحفظ لكل حساب
        self.assertEqual(win2.scope.mode(), "mine")

    def test_bell_text_and_click_unchanged(self):
        win = self.window("u_p1")
        self.assertTrue(win.bell.text().strip().startswith("🔔  الإشعارات"))
        with mock.patch.object(win, "goto_notifications") as m:
            win.bell.clicked.disconnect(); win.bell.clicked.connect(win.goto_notifications)
            win.bell.click()
        m.assert_called_once()


if __name__ == "__main__":
    unittest.main()
