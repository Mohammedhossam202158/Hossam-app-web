"""النظام الموحّد لتخصيص الجداول (المرحلة العاشرة):
- توسيع وتقليل عرض الأعمدة بالماوس وحفظها لكل مستخدم.
- إعادة ترتيب الأعمدة بالسحب وحفظ الترتيب لكل مستخدم.
- فرز تصاعدي/تنازلي صحيح حسب نوع البيانات (رقم، تاريخ/وقت، نص عربي طبيعي).
- يعمل بمرونة مع أي QTableWidget دون فرض مكوّن واحد على الجداول ذات الطبيعة الخاصة (مثل ListPage بفرزه من الخادم).
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from . import textutil

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- دوال نقية (تُختبر بلا PySide6)
def sort_key_text(value) -> str:
    """مفتاح فرز عربي طبيعي (2 قبل 10، توحيد الألف والياء والتاء المربوطة)."""
    return textutil.nat_key("" if value is None else str(value))


def sort_key_num(value) -> tuple[int, float]:
    """مفتاح فرز رقمي: الأرقام بالترتيب العددي والفارغ/None في الآخر."""
    if value is None or value == "":
        return (1, 0.0)
    try:
        return (0, float(value))
    except (TypeError, ValueError):
        return (1, 0.0)


def sort_key_date(value) -> tuple[int, float]:
    """مفتاح فرز للتاريخ والوقت: التواريخ الصالحة بترتيبها الزمني والفارغ في الآخر."""
    if value is None or value == "":
        return (1, 0.0)
    if isinstance(value, datetime):
        return (0, value.timestamp())
    if isinstance(value, date):
        return (0, float(value.toordinal()))
    return (1, 0.0)


def valid_visual_order(col_count: int, saved: list | None) -> list[int] | None:
    """يتحقق أن الترتيب المحفوظ للأعمدة تبديل صحيح لـ 0..col_count-1 وإلا يرجع None."""
    if not isinstance(saved, list) or len(saved) != col_count:
        return None
    try:
        ints = [int(x) for x in saved]
    except (TypeError, ValueError):
        return None
    return ints if sorted(ints) == list(range(col_count)) else None


def load_table_prefs(state_path: Path, user_key: str, table_key: str) -> dict:
    """يقرأ تفضيلات جدول لمستخدم بعينه من ui_state.json (بلا رفع أخطاء)."""
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        user_tables = data.get("tables", {}).get(user_key, {})
        prefs = user_tables.get(table_key)
        return dict(prefs) if isinstance(prefs, dict) else {}
    except Exception:
        return {}


def save_table_prefs(state_path: Path, user_key: str, table_key: str, prefs: dict) -> None:
    """يحفظ تفضيلات جدول لمستخدم بعينه في ui_state.json."""
    try:
        data = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("tables", {}).setdefault(user_key, {})[table_key] = prefs
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        log.warning("تعذّر حفظ تفضيلات الجدول (%s)", table_key)


# ---------------------------------------------------------------- طبقة Qt (تُحمَّل عند توفر PySide6)
try:
    from PySide6.QtCore import QObject, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QHeaderView, QTableWidget, QTableWidgetItem
    _HAS_QT = True
except ImportError:
    _HAS_QT = False

if _HAS_QT:
    SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 100

    class SortableItem(QTableWidgetItem):
        """خلية جدول تدعم الفرز الصحيح حسب النوع (رقم/تاريخ/نص عربي طبيعي) عبر SORT_ROLE."""

        def __lt__(self, other) -> bool:
            if isinstance(other, QTableWidgetItem):
                a = self.data(SORT_ROLE)
                b = other.data(SORT_ROLE)
                if a is not None and b is not None and type(a) is type(b):
                    try:
                        return a < b
                    except TypeError:
                        pass
                return sort_key_text(self.text()) < sort_key_text(other.text())
            return super().__lt__(other)

    def make_item(text: str, sort_key=None, align=None, user_data=None) -> SortableItem:
        item = SortableItem("" if text is None else str(text))
        item.setData(SORT_ROLE, sort_key if sort_key is not None else sort_key_text(text))
        if align is not None:
            item.setTextAlignment(align)
        if user_data is not None:
            item.setData(Qt.ItemDataRole.UserRole, user_data)
        return item

    def _current_user_key() -> str:
        from . import security
        me = security.current()
        return f"u_{me.id}" if me is not None else "default"

    def _state_path() -> Path:
        from .database import DATA_DIR
        return DATA_DIR / "ui_state.json"

    class TableController(QObject):
        """يدير تخصيص QTableWidget: تغيير عرض الأعمدة، سحب ترتيبها، الفرز، وحفظ التفضيلات لكل مستخدم."""

        def __init__(self, table: QTableWidget, key: str, default_widths: dict[int, int] | None = None, *,
                     sortable: bool = True, default_sort: tuple[int, bool] | None = None,
                     stretch_last: bool = False, min_width: int = 44):
            super().__init__(table)
            self.table = table
            self.key = key
            self.sortable = sortable
            self._restoring = False
            self._user_key = _current_user_key()
            self._sort_col: int | None = default_sort[0] if default_sort else None
            self._sort_desc: bool = default_sort[1] if default_sort else False

            self._save_timer = QTimer(self)
            self._save_timer.setSingleShot(True)
            self._save_timer.setInterval(350)
            self._save_timer.timeout.connect(self.save)

            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setMinimumSectionSize(min_width)
            header.setSectionsMovable(True)
            header.setStretchLastSection(stretch_last)
            header.setSectionsClickable(sortable)
            header.setSortIndicatorShown(sortable)
            if sortable:
                header.setToolTip("اضغط على عنوان العمود للترتيب، اسحب الحافة لتغيير العرض، أو اسحب العنوان لتغيير الترتيب")
            else:
                header.setToolTip("اسحب حافة العمود لتغيير عرضه أو اسحب عنوانه لتغيير ترتيبه")

            self._apply_initial(default_widths or {}, min_width)

            header.sectionResized.connect(self._schedule_save)
            header.sectionMoved.connect(self._schedule_save)
            if sortable:
                table.setSortingEnabled(True)
                header.sortIndicatorChanged.connect(self._on_sort_changed)
                if self._sort_col is not None and 0 <= self._sort_col < table.columnCount():
                    order = Qt.SortOrder.DescendingOrder if self._sort_desc else Qt.SortOrder.AscendingOrder
                    header.setSortIndicator(self._sort_col, order)
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.save)
                table.destroyed.connect(lambda _=None: self._detach_quit(app))

        def _detach_quit(self, app) -> None:
            try:
                app.aboutToQuit.disconnect(self.save)
            except (RuntimeError, TypeError):
                pass

        def _apply_initial(self, default_widths: dict[int, int], min_width: int) -> None:
            self._restoring = True
            try:
                prefs = load_table_prefs(_state_path(), self._user_key, self.key)
                n = self.table.columnCount()
                widths = prefs.get("widths")
                if isinstance(widths, list) and len(widths) == n:
                    for col, w in enumerate(widths):
                        self.table.setColumnWidth(col, max(int(w), min_width))
                else:
                    for col, w in default_widths.items():
                        if 0 <= col < n:
                            self.table.setColumnWidth(col, max(int(w), min_width))
                order = valid_visual_order(n, prefs.get("order"))
                if order is not None:
                    header = self.table.horizontalHeader()
                    for visual_idx, logical_idx in enumerate(order):
                        cur_visual = header.visualIndex(logical_idx)
                        if cur_visual != visual_idx:
                            header.moveSection(cur_visual, visual_idx)
                if self.sortable and "sort_col" in prefs:
                    sc = prefs.get("sort_col")
                    if isinstance(sc, int) and 0 <= sc < n:
                        self._sort_col = sc
                        self._sort_desc = bool(prefs.get("sort_desc", False))
            finally:
                self._restoring = False

        def _schedule_save(self, *_args) -> None:
            if not self._restoring:
                self._save_timer.start()

        def _on_sort_changed(self, logical_idx: int, order: Qt.SortOrder) -> None:
            if self._restoring:
                return
            self._sort_col = logical_idx
            self._sort_desc = order == Qt.SortOrder.DescendingOrder
            self._save_timer.start()

        def save(self) -> None:
            if self._restoring:
                return
            try:
                n = self.table.columnCount()
                header = self.table.horizontalHeader()
                widths = [self.table.columnWidth(i) for i in range(n)]
                order = [header.logicalIndex(v) for v in range(n)]
                prefs = {"widths": widths, "order": order}
                if self.sortable and self._sort_col is not None:
                    prefs["sort_col"] = self._sort_col
                    prefs["sort_desc"] = self._sort_desc
                save_table_prefs(_state_path(), self._user_key, self.key, prefs)
            except RuntimeError:
                pass

        @contextmanager
        def populating(self):
            """يعطّل الفرز وإعادة الرسم أثناء تعبئة الصفوف ثم يعيد الفرز المحفوظ تلقائيًا."""
            was_sorting = self.table.isSortingEnabled()
            self.table.setUpdatesEnabled(False)
            if was_sorting:
                self.table.setSortingEnabled(False)
            try:
                yield
            finally:
                if self.sortable:
                    self.table.setSortingEnabled(True)
                    if self._sort_col is not None and 0 <= self._sort_col < self.table.columnCount():
                        order = Qt.SortOrder.DescendingOrder if self._sort_desc else Qt.SortOrder.AscendingOrder
                        self.table.sortItems(self._sort_col, order)
                self.table.setUpdatesEnabled(True)

    def configure_table(table: QTableWidget, key: str, default_widths: dict[int, int] | None = None, *,
                        sortable: bool = True, default_sort: tuple[int, bool] | None = None,
                        stretch_last: bool = False, min_width: int = 44) -> TableController:
        """يركّب نظام التخصيص الموحّد على أي QTableWidget ويحفظ المرجع على الجدول نفسه."""
        ctrl = TableController(table, key, default_widths, sortable=sortable,
                               default_sort=default_sort, stretch_last=stretch_last, min_width=min_width)
        table._table_ctrl = ctrl
        return ctrl
