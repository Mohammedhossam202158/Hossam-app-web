"""المرحلة 6: (1) «مسح الفلاتر» يمسح نص البحث أيضًا ويحدّث النتائج  (2) منع التاريخ/الوقت المستقبلي للمكاتبات والإشارات فقط (خدمة + واجهة)."""
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from tests.test_final3_view_scope import ATT, Base3, rec
    from app import clock, services as sv
    from app.database import Session, Correspondence
    from app.security import AppError
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestFutureDates(Base3):
    def setUp(self):
        super().setUp()
        self.login("admin")
        self.today = clock.now().date()

    def save(self, kind="correspondence", **kw):
        return sv.save(rec(number=kw.pop("number", "F1"), **kw), kw.pop("cid", None), ATT, [], kind)

    def test_future_date_rejected_both_kinds(self):
        for kind in ("correspondence", "signal"):
            with self.assertRaises(AppError, msg=kind):
                self.save(kind, date=self.today + timedelta(days=1))

    def test_future_received_time_rejected(self):
        with self.assertRaises(AppError):
            self.save(received_at=clock.now() + timedelta(hours=3))

    def test_today_and_past_allowed_including_old_dates(self):
        for i, d in enumerate((self.today, self.today - timedelta(days=1), self.today.replace(year=self.today.year - 8))):
            for kind in ("correspondence", "signal"):
                self.save(kind, number=f"P{i}", date=d, received_at=None)

    def test_deadlines_may_be_future(self):
        self.save(number="D1", response_required=True, response_deadline=clock.now() + timedelta(days=5))

    def test_old_record_with_future_date_stays_editable_but_cannot_move_further(self):
        rid = self.save(number="O1")
        far = self.today + timedelta(days=400)
        with Session() as s, s.begin():                  # سجل قديم موجود مسبقًا بتاريخ مستقبلي (حالة بيانات فعلية)
            s.get(Correspondence, rid).date = far
        sv.save(rec(number="O1", date=far, title="عنوان معدّل"), rid, [], [], "correspondence")        # تعديل دون تغيير التاريخ
        with self.assertRaises(AppError):
            sv.save(rec(number="O1", date=far + timedelta(days=1)), rid, [], [], "correspondence")
        sv.save(rec(number="O1", date=self.today), rid, [], [], "correspondence")                      # تصحيحه إلى تاريخ صحيح مسموح

    def test_other_modules_dates_unchanged(self):
        import inspect
        from app import visits, voyages
        for mod in (visits, voyages):
            self.assertNotIn("_check_not_future", inspect.getsource(mod))

    def test_form_limits_dates_to_today(self):
        from PySide6.QtCore import QDate
        from app.ui import CorrespondenceDialog
        dlg = CorrespondenceDialog(None, None, "correspondence") if CorrespondenceDialog.__init__.__code__.co_argcount >= 4 else None
        if dlg is None:
            self.skipTest("توقيع النموذج مختلف")
        t = self.today
        self.assertEqual(dlg.date.maximumDate(), QDate(t.year, t.month, t.day))
        self.assertEqual(dlg.received_date.maximumDate(), QDate(t.year, t.month, t.day))


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestClearFilters(Base3):
    def setUp(self):
        super().setUp()
        from tests import scopehelper
        scopehelper.see_all(self)                          # نطاق العرض الافتراضي «ما يخصني» يُخفي كل شيء عن حساب بلا ربط
        self.login("admin")

    def test_list_page_clear_resets_search_and_refreshes(self):
        from app.ui import ListPage
        for i in range(3):
            sv.save(rec(number=f"S{i}", title="شيء" if i else "هدف فريد"), None, ATT, [], "correspondence")
        page = ListPage("correspondence")
        page.search_box.setText("هدف فريد"); page.timer.stop(); page._from_start()
        self.assertEqual(page.table.rowCount(), 1)
        page.panel.clear_btn.click()                       # الزر الفعلي في اللوحة
        self.assertEqual(page.search_box.text(), "")
        self.assertEqual(page.table.rowCount(), 3)

    def test_visits_and_voyages_clear_search_too(self):
        from app.ui_visits import VisitsPage
        from app.ui_voyages import VoyagesPage
        for cls in (VisitsPage, VoyagesPage):
            page = cls()
            page.search_box.setText("نص")
            page._search_timer.stop()
            page.clear_filters()
            self.assertEqual(page.search_box.text(), "", cls.__name__)
            self.assertFalse(page._search_timer.isActive(), cls.__name__)

    def test_distribution_clear_resets_text_fields(self):
        from app.ui_distribution import ElectronicDistributionsPage
        page = ElectronicDistributionsPage()
        page.panel.number.setText("5") if hasattr(page, "panel") else None
        target = getattr(page, "panel", page)
        target.number.setText("5"); target.text.setText("س")
        target.clear()
        self.assertEqual((target.number.text(), target.text.text()), ("", ""))


if __name__ == "__main__":
    unittest.main()
