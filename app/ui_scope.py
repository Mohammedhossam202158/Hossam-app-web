"""زر «نطاق العرض» الموحّد: اختيار واحد لكل حساب (ما يخص حسابي فقط / عرض جميع البيانات) في الشريط العلوي المشترك فيظهر في كل شاشات البرنامج،
وتغييره ينعكس فورًا على كل الصفحات عبر BUS (follow_scope). الحفظ والتطبيق في الخلفية (viewscope)؛ هذا الودجت يعرض الاختيار ويبلّغ فقط."""
from __future__ import annotations

import weakref

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QObject, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QStackedWidget, QTableView,
                               QVBoxLayout, QWidget)

from . import security, textutil, viewscope
from .ui import FlowLayout, SegmentBar, make_button, page_title, safe

VIEW_AS = "view_as"                          # الاختيار الثالث للمدير فقط: «عرض حساب شخص» (لا يُحفظ كنطاق ولا يغيّر view_mode)
VIEW_AS_LABEL = "عرض حساب شخص 👤"


class ScopeBus(QObject):
    """قناة مشتركة بين كل الأزرار: changed(mode) بعد حفظ الاختيار. كائن واحد للبرنامج."""
    changed = Signal(str)


BUS = ScopeBus()


class _AccountModel(QAbstractTableModel):
    """نموذج قراءة فقط لقائمة الحسابات (الجدول يرسم الصفوف الظاهرة فقط فيتحمل آلاف الحسابات)."""
    COLS = ["الحساب", "الشخص", "الفرع", "العمل الإضافي"]
    SORT_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, rows: list[dict], parent=None):
        super().__init__(parent)
        self.rows = rows
        self.hay = [textutil.normalize(" ".join([r["full_name"], r["username"], r["person"], r["branch"], *r["positions"]])) for r in rows]   # يُحسب مرة واحدة للبحث السريع
        self.cache = [self._values(r) for r in rows]
        self.keys = [[textutil.normalize(v) for v in vals] for vals in self.cache]

    @staticmethod
    def _values(r: dict) -> list[str]:
        return [r["label"], r["person"] or "غير مرتبط", r["branch"] or "غير مرتبط", "، ".join(r["positions"]) or "—"]

    def rowCount(self, parent=QModelIndex()) -> int:              # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:           # noqa: N802
        return 0 if parent.isValid() else len(self.COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):   # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.cache[index.row()][index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return value
        if role == self.SORT_ROLE:
            return self.keys[index.row()][index.column()]
        if role == Qt.ItemDataRole.ForegroundRole and value == "غير مرتبط":
            return Qt.GlobalColor.gray
        return None


class _AccountProxy(QSortFilterProxyModel):
    """بحث بكل كلمات النص (الحساب/الشخص/الفرع/الأعمال/اسم المستخدم) وترتيب بنص مطبَّع (عربي صحيح)."""

    def __init__(self, model: _AccountModel, parent=None):
        super().__init__(parent)
        self.setSourceModel(model)
        self.setSortRole(_AccountModel.SORT_ROLE)
        self.words: list[str] = []

    def set_words(self, words: list[str]) -> None:
        self.words = words
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, _parent) -> bool:      # noqa: N802
        src = self.sourceModel()
        if src is None:
            return False
        hay = src.hay[source_row]
        return all(w in hay for w in self.words)


class AccountPickerDialog(QDialog):
    """اختيار حساب لـ«عرض حساب شخص»: الحسابات النشطة فقط، بحث سريع، أعمدة (الحساب/الشخص/الفرع/العمل الإضافي) قابلة لتغيير العرض والترتيب بالسحب والفرز
    تصاعديًا/تنازليًا بالضغط على الترويسة، ويُحفظ العرض والترتيب والفرز بعد إغلاق البرنامج (data/ui_state). الجدول Model/View فيتحمل عددًا كبيرًا من الحسابات."""
    STATE_KEY = "view_as_picker"
    DEFAULT_WIDTHS = [240, 200, 180, 280]
    COL_RATIOS = (0.27, 0.23, 0.19, 0.31)

    def __init__(self, parent=None, current_id: int | None = None):
        super().__init__(parent)
        self.setWindowTitle("عرض حساب شخص")
        self.setMinimumSize(680, 440)
        self.resize(1040, 600)
        self.setSizeGripEnabled(True)
        self.selected_id: int | None = None
        self._user_resized = False
        self.rows = viewscope.list_accounts()
        # ربط النموذج والوسيط بالنافذة (وليس الوسيط بالنموذج) لمنع دورة مرجعية تسبب تعطل PySide6 أثناء جمع القمامة (GC)
        self.model_ = _AccountModel(self.rows, self)
        self.proxy = _AccountProxy(self.model_, self)
        self.search = QLineEdit(); self.search.setPlaceholderText("🔎  ابحث باسم الشخص أو الحساب أو الفرع أو العمل الإضافي...")
        self.search.setMinimumHeight(36)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True); self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed); self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setWordWrap(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)      # تغيير عرض كل عمود يدويًا مع ملاءمة العرض المتاح
        header.setSectionsMovable(True); header.setStretchLastSection(True); header.setSortIndicatorShown(True)
        header.setMinimumSectionSize(90)
        self.table.setSortingEnabled(True)
        for c, w in enumerate(self.DEFAULT_WIDTHS):
            self.table.setColumnWidth(c, w)
        self._restore_state()
        header.sectionResized.connect(self._on_section_resized)
        self.table.selectionModel().selectionChanged.connect(lambda *_a: self._sync())
        self.table.doubleClicked.connect(lambda *_a: self.accept_choice())
        QShortcut(QKeySequence(Qt.Key.Key_Return), self.table, activated=self.accept_choice)
        QShortcut(QKeySequence(Qt.Key.Key_Enter), self.table, activated=self.accept_choice)
        title = page_title("عرض حساب شخص")
        hint = QLabel("اختر حسابًا لمعاينة بياناته ومتأخراته (للعرض فقط — لا يغيّر حسابك ولا ينفّذ أي إجراء نيابةً عنه). اضغط مرتين على أي صف للاختيار.")
        hint.setObjectName("pageSub"); hint.setWordWrap(True)
        self.count = QLabel(); self.count.setObjectName("pageSub")
        self.ok = make_button("عرض متأخرات هذا الحساب", self.accept_choice, "success")
        self.ok.setDefault(True)
        cancel = make_button("إلغاء", self.reject, "gray")
        buttons = QHBoxLayout(); buttons.setSpacing(8)
        buttons.addWidget(self.ok); buttons.addWidget(cancel); buttons.addStretch(1); buttons.addWidget(self.count)
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 14, 18, 14); lay.setSpacing(10)
        lay.addWidget(title); lay.addWidget(hint); lay.addWidget(self.search); lay.addWidget(self.table, 1); lay.addLayout(buttons)
        self.current_id = current_id
        self._fill()

    def _on_section_resized(self, _col: int, _old: int, _new: int) -> None:
        if self.isVisible():
            self._user_resized = True

    def _fit_columns_to_viewport(self, force: bool = False) -> None:
        """توزيع عرض الأعمدة الأربعة على كامل العرض المتاح بدون تمرير أفقي."""
        avail = max(self.table.viewport().width() - 4, 400)
        n = len(_AccountModel.COLS)
        cur = [self.table.columnWidth(c) for c in range(n)]
        total = sum(cur)
        header = self.table.horizontalHeader()
        header.blockSignals(True)
        try:
            if force or not self._user_resized:
                used = 0
                for c in range(n - 1):
                    w = max(90, int(avail * self.COL_RATIOS[c]))
                    self.table.setColumnWidth(c, w)
                    used += w
                self.table.setColumnWidth(n - 1, max(110, avail - used))
            elif total > avail:
                scale = avail / total
                used = 0
                for c in range(n - 1):
                    w = max(90, int(cur[c] * scale))
                    self.table.setColumnWidth(c, w)
                    used += w
                self.table.setColumnWidth(n - 1, max(110, avail - used))
        finally:
            header.blockSignals(False)

    def showEvent(self, event) -> None:       # noqa: N802
        super().showEvent(event)
        self._fit_columns_to_viewport()

    def resizeEvent(self, event) -> None:     # noqa: N802
        super().resizeEvent(event)
        self._fit_columns_to_viewport()

    # ------------------------------------------------------------ حفظ/استعادة العرض والترتيب
    def _restore_state(self) -> None:
        from .ui import _state_get
        state = _state_get("tables", self.STATE_KEY, None)
        if not isinstance(state, dict):
            return
        n = len(_AccountModel.COLS)
        header = self.table.horizontalHeader()
        widths = state.get("widths")
        if isinstance(widths, list) and len(widths) == n:
            for c, w in enumerate(widths):
                if isinstance(w, int) and w >= 40:
                    self.table.setColumnWidth(c, w)
        order = state.get("order")
        if isinstance(order, list) and sorted(order) == list(range(n)):
            for visual, logical in enumerate(order):
                header.moveSection(header.visualIndex(logical), visual)
        sort = state.get("sort")
        if isinstance(sort, list) and len(sort) == 2 and isinstance(sort[0], int) and 0 <= sort[0] < n:
            self.table.sortByColumn(sort[0], Qt.SortOrder.DescendingOrder if sort[1] else Qt.SortOrder.AscendingOrder)

    def _save_state(self) -> None:
        from .ui import _state_set
        header = self.table.horizontalHeader()
        n = len(_AccountModel.COLS)
        sort_col = header.sortIndicatorSection()
        _state_set("tables", self.STATE_KEY, {
            "widths": [self.table.columnWidth(c) for c in range(n)],
            "order": [header.logicalIndex(v) for v in range(n)],
            "sort": [sort_col, 1 if header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder else 0] if header.isSortIndicatorShown() and 0 <= sort_col < n else None,
        })

    def done(self, result: int) -> None:
        try:
            self._save_state()
        except Exception:
            pass
        super().done(result)

    # ------------------------------------------------------------ البيانات
    @property
    def shown(self) -> list[dict]:
        """الصفوف الظاهرة الآن بترتيب الجدول (بعد البحث والفرز)."""
        return [self.rows[self.proxy.mapToSource(self.proxy.index(i, 0)).row()] for i in range(self.proxy.rowCount())]

    def _fill(self) -> None:
        self.proxy.set_words(textutil.normalize(self.search.text()).split())
        self.count.setText(f"{self.proxy.rowCount()} من {len(self.rows)} حساب")
        pick = 0
        for i, r in enumerate(self.shown):
            if r["id"] == self.current_id:
                pick = i
                break
        if self.proxy.rowCount():
            self.table.selectRow(pick)
            self.table.scrollTo(self.proxy.index(pick, 0))
        self._sync()

    def _row(self) -> int:
        idx = self.table.currentIndex()
        return idx.row() if idx.isValid() and self.table.selectionModel().isRowSelected(idx.row(), QModelIndex()) else -1

    def _sync(self) -> None:
        self.ok.setEnabled(self._row() >= 0)

    def accept_choice(self) -> None:
        row = self._row()
        if row >= 0:
            self.selected_id = self.rows[self.proxy.mapToSource(self.proxy.index(row, 0)).row()]["id"]
            self.accept()


class ScopeToggle(QWidget):
    """زر ثنائي الوضع. `changed` يصدر عند أي تغيير (من هذا الزر أو من غيره) ليُحدّث صاحبه صفحته."""
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("scopeToggle")
        items = [(viewscope.MINE, "👤  " + viewscope.LABELS[viewscope.MINE]), (viewscope.ALL, "🌐  " + viewscope.LABELS[viewscope.ALL])]
        if security.can("manage_users"):                  # الاختيار الثالث للمدير فقط
            items.append((VIEW_AS, VIEW_AS_LABEL))
        self.bar = SegmentBar(items, VIEW_AS if viewscope.view_as_info() else viewscope.get_mode())
        self._last = self.bar.value()
        self.bar.changed.connect(self._picked)
        lab = QLabel("نطاق العرض:"); lab.setObjectName("fieldLabel")
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        lay.addWidget(lab); lay.addWidget(self.bar)
        self._sync_label()
        self.setToolTip("يحدد البيانات التي تراها في كل شاشات البرنامج (المكاتبات والإشارات والزيارات والطلعات والمتابعة والتوزيعات والإشعارات والتقارير) ولا يغيّر صلاحياتك. "
                        "القوائم المرجعية (إدارة القوائم) والنسخ الاحتياطي لا تتأثر به.")
        ref = weakref.ref(self)

        def _on_bus(mode: str) -> None:
            obj = ref()
            if obj is not None:
                obj._external(mode)

        BUS.changed.connect(_on_bus)
        self.destroyed.connect(lambda _=None, fn=_on_bus: _safe_disconnect(BUS.changed, fn))

    def mode(self) -> str:
        return self.bar.value()

    @safe
    def _picked(self) -> None:
        value = self.bar.value()
        if value == VIEW_AS:
            self._choose()
            return
        viewscope.clear_view_as()                        # الرجوع إلى «ما يخص حسابي» أو «عرض جميع البيانات» يلغي وضع الحساب المختار
        mode = viewscope.set_mode(value)
        self._last = value
        BUS.changed.emit(mode)

    @safe
    def _choose(self) -> None:
        """يفتح قائمة الحسابات (أول مرة أو للتغيير). الإلغاء يعيد الاختيار السابق دون أي تغيير."""
        current = viewscope.view_as_info()
        dlg = AccountPickerDialog(self.window(), current["id"] if current else None)
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_id is not None:
                viewscope.set_view_as(dlg.selected_id)
                self.bar.set_value(VIEW_AS, emit=False)
                self._last = VIEW_AS
                self._sync_label()
                BUS.changed.emit(VIEW_AS)
            else:
                self.bar.set_value(self._last, emit=False)
        finally:
            try:
                dlg.table.setModel(None)
                dlg.proxy.setSourceModel(None)
            except RuntimeError:
                pass
            dlg.deleteLater()

    def _sync_label(self) -> None:
        """الزر الثالث يعرض اسم الحساب المختار بوضوح (ويبقى باسمه الأصلي لو لا اختيار)؛ الضغط عليه مجددًا يفتح قائمة التغيير."""
        button = self.bar.buttons.get(VIEW_AS)
        if button is None:
            return
        info = viewscope.view_as_info()
        if info is None:
            button.setText(VIEW_AS_LABEL)
            self._relayout()
            button.setToolTip("المدير فقط: اختر حسابًا لمعرفة متأخراته في مركز المتابعة والتوزيعات الإلكترونية (للعرض فقط، دون تغيير حسابك ودون أي إجراء نيابةً عنه).")
            return
        name = info["label"] if len(info["label"]) <= 22 else info["label"][:21] + "…"
        button.setText(f"👤  حساب: {name}  ✎")
        self._relayout()
        button.setToolTip(f"الحساب المعروض: {info['label']} (@{info['username']}) • {info['role_label']} • الشخص: {info['person'] or 'غير مرتبط'} • الفرع: "
                          f"{info['branch'] or 'غير مرتبط'}" + (f" • الأعمال الإضافية: {'، '.join(info['positions'])}" if info["positions"] else "")
                          + "\nاضغط لتغيير الحساب المعروض. للرجوع اختر «ما يخص حسابي فقط» أو «عرض جميع البيانات».")

    def _relayout(self) -> None:
        """تغيّر طول نص الزر فيجب أن يتسع إطار نطاق العرض له (التخطيط الملتف لا يعيد القياس وحده) وإلا نزل الزر لسطر مخفي."""
        self.bar.layout().invalidate()
        widget = self.bar
        while widget is not None:
            widget.updateGeometry()
            if widget.layout() is not None:
                widget.layout().invalidate()
            widget = widget.parentWidget()

    def _external(self, mode: str) -> None:
        """تغيّر الاختيار من زر آخر (أو من البرنامج): نطابقه دون كتابة جديدة، ثم نبلّغ الصفحة."""
        try:
            if mode in self.bar.buttons and self.bar.value() != mode:
                self.bar.set_value(mode, emit=False)
            self._last = self.bar.value()
            self._sync_label()
            self.changed.emit(mode)
        except RuntimeError:                      # الودجت حُذف أثناء تسجيل خروج/إعادة بناء النافذة
            pass

    def reload(self) -> None:
        """يقرأ المحفوظ للحساب الحالي (بعد تسجيل دخول جديد). وضع «عرض حساب شخص» لا يبقى بعد تسجيل دخول جديد."""
        viewscope.clear_view_as(everyone=True)
        self.bar.set_value(viewscope.get_mode(), emit=False)
        self._last = self.bar.value()
        self._sync_label()


class _ShowFilter(QObject):
    """ينفّذ تحديثًا مؤجَّلًا لصفحة كانت مخفية وقت تغيير النطاق، عند ظهورها فقط."""

    def __init__(self, owner: QWidget, run):
        super().__init__(owner)
        self._owner, self._run = owner, run

    def eventFilter(self, obj, event) -> bool:          # noqa: N802
        if obj is self._owner and event.type() == QEvent.Type.Show:
            self._run()
        return False


def _hidden_in_stack(widget: QWidget) -> bool:
    """True لو الصفحة داخل QStackedWidget وليست الصفحة الحالية (مخفية فلا داعي لتحديثها الآن)."""
    child, parent = widget, widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QStackedWidget) and parent.currentWidget() is not child:
            return True
        child, parent = parent, parent.parentWidget()
    return False


def _safe_disconnect(signal, slot) -> None:
    try:
        signal.disconnect(slot)
    except (RuntimeError, TypeError, SystemError):
        pass


def follow_scope(owner: QWidget, handler) -> None:
    """تسجيل صفحة لتتحدّث عند تغيّر نطاق العرض من الزر الوحيد في الشريط العلوي. handler(mode) يُستدعى بعد حفظ الاختيار؛ ويُتجاهل لو حُذفت الصفحة.
    للسرعة: الصفحة المخفية (غير الحالية في القائمة الجانبية) لا تُعاد بناؤها الآن بل تُحدَّث عند فتحها (نفس النتيجة بنفس النطاق، دون إهدار استعلامات
    على صفحات لا يراها المستخدم). الصفحة الظاهرة تتحدّث فورًا كما كانت."""
    pending: dict = {"mode": None}

    def run_now(mode: str) -> None:
        try:
            handler(mode)
        except RuntimeError:                      # الصفحة حُذفت أثناء تسجيل خروج/إعادة بناء النافذة
            pass

    def call(mode: str) -> None:
        try:
            hidden = _hidden_in_stack(owner)
        except RuntimeError:
            return
        if hidden:
            pending["mode"] = mode
            return
        pending["mode"] = None
        run_now(mode)

    def on_show() -> None:
        mode, pending["mode"] = pending["mode"], None
        if mode is not None:
            run_now(mode)

    owner.installEventFilter(_ShowFilter(owner, on_show))
    BUS.changed.connect(call)
    owner.destroyed.connect(lambda _=None: _safe_disconnect(BUS.changed, call))


class ViewAsBanner(QFrame):
    """شريط يظهر فقط في مركز المتابعة والتوزيعات الإلكترونية أثناء «عرض حساب شخص»: يوضح لمن يخص الحساب المعروض (الشخص والفرع والأعمال الإضافية)
    وأن العرض للقراءة فقط. حبوب بنفس لغة الشريط العلوي، وتلتف لسطر ثانٍ لو ضاق العرض."""

    PILL = "background: %s; border: 1px solid %s; border-radius: 11px; padding: 3px 10px; color: %s;"

    def __init__(self):
        super().__init__()
        self.setObjectName("viewAsBanner")
        self.setStyleSheet("QFrame#viewAsBanner { background: #f5f7ff; border: 1px solid #c7d2fe; border-radius: 12px; }")
        self.flow = FlowLayout(self, 10, 8, 6)
        self._texts: list[str] = []
        self.refresh()
        ref = weakref.ref(self)

        def _on_bus(_m: str) -> None:
            obj = ref()
            if obj is not None:
                obj._safe_refresh()

        self._bus_slot = _on_bus
        BUS.changed.connect(_on_bus)
        self.destroyed.connect(lambda _=None, fn=_on_bus: _safe_disconnect(BUS.changed, fn))

    def _safe_refresh(self) -> None:
        try:
            self.refresh()
        except RuntimeError:
            pass

    def text(self) -> str:
        return " | ".join(self._texts)

    def _add(self, text: str, css: str, tip: str = "") -> None:
        label = QLabel(text); label.setStyleSheet(css + " font-size: 13px;")
        if tip:
            label.setToolTip(tip)
        self._texts.append(text)
        self.flow.addWidget(label)

    def refresh(self) -> None:
        while self.flow.count():
            item = self.flow.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._texts = []
        info = viewscope.view_as_info()
        self.setVisible(info is not None)
        if info is None:
            return
        none = "غير مرتبط"
        self._add("👁  عرض حساب (للقراءة فقط):", "color: #475569; font-weight: bold; background: transparent; border: none;")
        self._add(f"👤  {info['label']} (@{info['username']}) • {info['role_label']}", self.PILL % ("#e0e7ff", "#a5b4fc", "#1e1b4b") + " font-weight: bold;")
        self._add(f"الشخص: {info['person'] or none}", self.PILL % ("#ffffff", "#c7d2fe", "#94a3b8" if not info["person"] else "#1e1b4b"))
        self._add(f"الفرع: {info['branch'] or none}", self.PILL % ("#f0fdf4", "#bbf7d0", "#94a3b8" if not info["branch"] else "#14532d"))
        if info["positions"]:
            self._add("العمل الإضافي:", "color: #64748b; background: transparent; border: none;")
            for name in info["positions"]:
                self._add(name, self.PILL % ("#fef3c7", "#fde68a", "#78350f"))
        else:
            self._add("العمل الإضافي: لا يوجد", self.PILL % ("#fffbeb", "#fde68a", "#94a3b8"))
        self._add("لا يُنفَّذ أي إجراء ولا تأكيد اطلاع نيابةً عنه.", "color: #64748b; background: transparent; border: none;")
