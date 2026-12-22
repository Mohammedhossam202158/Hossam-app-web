"""المرحلة 2: تحميل تدريجي للمكاتبات والإشارات، إخفاء تاريخ الاستلام افتراضيًا، الترتيب، إزالة زر نسخ الرقم، وربط الوارد بالصادر من قائمة.
الجزء الساكن لا يحتاج PySide6؛ الجزء التفاعلي يعمل حيث تتوفر SQLAlchemy وPySide6 (مثل اختبارات الواجهة الأخرى)."""
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = ROOT / "app"

try:
    from tests.test_final3_view_scope import ATT, Base3, rec
    from app import clock, services as sv
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


class TestPhase2Static(unittest.TestCase):
    def setUp(self):
        self.ui = (APP / "ui.py").read_text(encoding="utf-8")

    def test_no_next_prev_buttons_and_no_copy_number(self):
        self.assertNotIn("btn_next", self.ui)
        self.assertNotIn("btn_prev", self.ui)
        self.assertNotIn("def copy_number", self.ui)
        self.assertNotIn('f"نسخ رقم ال{self.one}"', self.ui)

    def test_infinite_loading_is_wired_to_scrollbar(self):
        self.assertIn("verticalScrollBar().valueChanged.connect(self._maybe_more)", self.ui)
        self.assertIn("def load_more", self.ui)
        self.assertIn("r.id not in known", self.ui)                     # لا تكرار أثناء التحميل

    def test_received_hidden_by_default_but_kept_in_filters(self):
        self.assertIn('DEFAULT_HIDDEN = ["id", "received"]', self.ui)
        self.assertIn('("received", "تاريخ الاستلام", "received", 115)', self.ui)        # العمود موجود ويمكن إظهاره
        self.assertIn("received_from", (APP / "reports.py").read_text(encoding="utf-8"))   # الفلتر باقٍ

    def test_date_format_is_day_month_year(self):
        self.assertIn('d.strftime("%d/%m/%Y")', self.ui)

    def test_link_button_opens_candidate_list(self):
        body = self.ui[self.ui.index("    def open_related"):self.ui.index("    def open_history")]
        self.assertIn("SelectRecordDialog(", body)
        self.assertIn('"صادر" if record.type == "وارد" else "وارد"', body)


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestPhase2UI(Base3):
    def setUp(self):
        super().setUp()
        from tests import scopehelper
        scopehelper.see_all(self)
        self.login("admin")
        self.today = clock.now().date()

    def make(self, n, kind="correspondence", ctype="وارد"):
        for i in range(n):
            sv.save(rec(ctype, number=f"{ctype[0]}{i:04d}", date=self.today - timedelta(days=i % 300), received_at=None), None, ATT, [], kind)

    def page(self, kind="correspondence"):
        from app.ui import ListPage
        p = ListPage(kind)
        p._from_start()
        return p

    def test_progressive_loading_no_duplicates_and_newest_first(self):
        self.make(230)
        p = self.page()
        self.assertEqual((p.table.rowCount(), p.total), (100, 230))
        self.assertEqual(p.table.item(0, p.col["date"]).text(), self.today.strftime("%d/%m/%Y"))     # الأحدث أولًا + تنسيق يوم/شهر/سنة
        p.load_more(); p.load_more(); p.load_more()
        ids = [r.id for r in p.rows]
        self.assertEqual((len(ids), len(set(ids)), p.table.rowCount()), (230, 230, 230))
        p.load_more()
        self.assertEqual(p.table.rowCount(), 230)

    def test_sort_and_search_cover_all_data_not_only_loaded(self):
        self.make(150)
        p = self.page()
        p._header_clicked(p.col["date"])                                  # تبديل إلى تصاعدي
        first = p.table.item(0, p.col["date"]).text()
        oldest = (self.today - timedelta(days=149)).strftime("%d/%m/%Y")
        self.assertEqual(first, oldest)
        sv.save(rec(number="ZZ1", title="هدف فريد", date=self.today - timedelta(days=400), received_at=None), None, ATT, [], "correspondence")
        p = self.page()
        self.assertEqual(p.table.rowCount(), 100)                          # الأقدم ليس ضمن أول 100 محمّل
        p.search_box.setText("هدف فريد"); p.timer.stop(); p._from_start()
        self.assertEqual(p.table.rowCount(), 1)

    def test_received_hidden_by_default_and_no_copy_button(self):
        from PySide6.QtWidgets import QPushButton
        p = self.page()
        self.assertTrue(p.table.isColumnHidden(p.col["received"]))
        texts = [b.text() for b in p.findChildren(QPushButton)]
        self.assertFalse(any("نسخ رقم" in t for t in texts))
        self.assertTrue(any("ربط وارد/صادر" in t for t in texts))

    def test_link_candidates_are_opposite_type_unlinked_and_sorted(self):
        from app.ui import SelectRecordDialog
        self.make(3, ctype="وارد")
        self.make(5, ctype="صادر")
        rows = sv.search("", ctype="وارد", kind="correspondence")
        inc = rows[0]
        outs = sv.search("", ctype="صادر", kind="correspondence")
        sv.link_records(inc.id, outs[0].id, "correspondence")
        linked = {r.id for r in sv.related_records(inc.id, "correspondence")}
        dlg = SelectRecordDialog(None, "correspondence", "صادر", linked | {inc.id})
        got = {r.id for r in dlg.rows}
        self.assertTrue(all(r.type == "صادر" for r in dlg.rows))
        self.assertEqual(got, {r.id for r in outs} - linked)
        dates = [r.date for r in dlg.rows]
        self.assertEqual(dates, sorted(dates, reverse=True))              # الأحدث أولًا


if __name__ == "__main__":
    unittest.main()
