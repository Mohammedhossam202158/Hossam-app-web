"""لوحة المعلومات التفاعلية ومركز المتابعة.
كل رقم وكل شريحة في رسم بياني قابلة للضغط وتفتح القائمة التي صنعت الرقم (نفس البيانات تمامًا)."""
from __future__ import annotations

import dataclasses
import functools
import logging

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import clock, dist_rules, reports, security, status_style, ui_table, workflow
from . import services as sv
from .security import AppError, PermissionDenied
from .ui import (REFRESH_TIP, CorrespondenceDialog, DoubleClickFrame, FilterPanel, FlowLayout, PresentationDialog, ResponseDialog, SeenBar,
                 SegmentBar, SingleClickGuard, ask, complete_reply_flow, open_record_attachments, _combo,
                 color_item, fmt, fmt_dt, info, make_button, make_card, page_title, rich_tip, safe, toast)

KIND_NAMES = {"correspondence": "مكاتبة", "signal": "إشارة"}


def _guard(fn):
    """يعرض أخطاء الصلاحيات/التحقق برسالة واضحة بدل إسقاط البرنامج (لكائنات ليست QWidget: تعرض على owner)."""
    @functools.wraps(fn)
    def wrapper(self, *args):
        try:
            return fn(self, *args)
        except (PermissionDenied, AppError) as e:
            QMessageBox.warning(self.owner, "تنبيه", str(e))
        except Exception:
            logging.getLogger(__name__).exception("خطأ في %s", fn.__name__)
            QMessageBox.critical(self.owner, "خطأ", "حدث خطأ غير متوقع. التفاصيل في logs/application.log")
    return wrapper


class ItemsTable(QTableWidget):
    """جدول عناصر (سجلات أو مهام) مع فتح السجل ومرفقاته وعرضه وردّه."""
    COLS = ["الوحدة", "النوع", "الرقم", "التاريخ", "العنوان", "الجهة", "البند", "المعروض عليه / المسؤول",
            "الحالة", "منذ", "مدة الانتظار"]
    STATE_COL = 8

    def __init__(self):
        super().__init__(0, len(self.COLS))
        self.items: list[dict] = []
        self.setHorizontalHeaderLabels(self.COLS)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setMouseTracking(True)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(38)
        self._table_ctrl = ui_table.configure_table(
            self, "items_table",
            {0: 70, 1: 60, 2: 90, 3: 115, 4: 220, 5: 140, 6: 115, 7: 220, 8: 125, 9: 150, 10: 120},
            default_sort=(3, True), stretch_last=True,
        )

    def load(self, items: list[dict]) -> None:
        self.items = items
        with self._table_ctrl.populating():
            self.setRowCount(len(items))
            for i, it in enumerate(items):
                vals = (
                    (KIND_NAMES[it["kind"]], ui_table.sort_key_text(KIND_NAMES[it["kind"]])),
                    (it["type"], ui_table.sort_key_text(it["type"])),
                    (it["number"], ui_table.sort_key_text(it["number"])),
                    (fmt(it["date"]), ui_table.sort_key_date(it["date"])),
                    (it["title"], ui_table.sort_key_text(it["title"])),
                    (it["party"], ui_table.sort_key_text(it["party"])),
                    (it["category"], ui_table.sort_key_text(it["category"])),
                    (it["target"], ui_table.sort_key_text(it["target"])),
                    (it["state_label"], ui_table.sort_key_text(it["state_label"])),
                    (fmt_dt(it["since"]) if it["since"] else "", ui_table.sort_key_date(it["since"])),
                    (it["overdue"], ui_table.sort_key_text(it["overdue"])),
                )
                for j, (v, sk) in enumerate(vals):
                    cell = ui_table.make_item(v, sk, user_data=i if j == 0 else None)
                    if v and j in (4, 5, 7):
                        cell.setToolTip(rich_tip(v))
                    if j == self.STATE_COL and it["state"]:
                        if it.get("purpose") == "response":                       # الرد: أحمر حتى يتم الرد (النص بجانبه يبيّن الحالة)
                            color_item(cell, status_style.response_color(True, it["state"] == workflow.COMPLETED))
                        else:
                            color_item(cell, "#b45309" if it["state"] == workflow.PENDING else workflow.STATE_COLORS.get(it["state"]))
                        cell.setToolTip("اضغط لفتح العرض/الرد واعتماد الإنجاز مباشرة")
                    self.setItem(i, j, cell)

    def selected(self) -> dict | None:
        r = self.currentRow()
        if r < 0 and self.rowCount() == 1:
            r = 0
        if r < 0 or r >= self.rowCount():
            info(self, "اختر سطرًا من الجدول أولًا.")
            return None
        first = self.item(r, 0)
        idx = first.data(Qt.ItemDataRole.UserRole) if first is not None else r
        if idx is None or idx < 0 or idx >= len(self.items):
            info(self, "اختر سطرًا من الجدول أولًا.")
            return None
        return self.items[idx]


class ItemActions(QHBoxLayout):
    """أزرار مشتركة تعمل على السطر المحدد في ItemsTable."""

    def __init__(self, owner: QWidget, table: ItemsTable, on_change):
        super().__init__()
        self.owner, self.table, self.on_change = owner, table, on_change
        self.setSpacing(8)
        self.addWidget(make_button("📎 فتح المرفق", self.open_attachments, "success"))
        self.addWidget(make_button("تعديل السجل", self.open_record, "gray"))
        self.addWidget(make_button("مهام العرض", self.open_presentation, "gray"))
        self.addWidget(make_button("الرد", self.open_response, "gray"))
        self._click_guard = SingleClickGuard(owner, self._cell_clicked)
        table.cellClicked.connect(self._click_guard.click)

    def on_double_click(self) -> None:
        """الضغط المزدوج على أي سطر: يفتح المرفق (وتُلغى ضغطة «الحالة» المعلّقة كي لا تُفتح نافذة قبله)."""
        self._click_guard.cancel()
        self.open_attachments()

    @_guard
    def _cell_clicked(self, row: int, col: int) -> None:
        """الضغط الواحد على «الحالة» يفتح نافذة العرض أو الرد الخاصة بالبند لاعتماد الإنجاز (وليست نافذة تعديل السجل)."""
        if col != ItemsTable.STATE_COL or row >= len(self.table.items):
            return
        it = self.table.items[row]
        if it.get("purpose") == "response":
            dialog = ResponseDialog
        elif "عرض" in it["category"]:
            dialog = PresentationDialog
        else:
            return                                              # لا تُفتح نافذة تعديل السجل بالضغط؛ زر «تعديل السجل» للتعديل
        dialog(self.owner, it["record_id"], it["kind"]).exec()
        self.on_change()

    def _run(self, dialog_cls) -> None:
        it = self.table.selected()
        if it:
            dialog_cls(self.owner, it["record_id"], it["kind"]).exec()
            self.on_change()

    @_guard
    def open_record(self) -> None:
        self._run(CorrespondenceDialog)

    @_guard
    def open_attachments(self) -> None:
        it = self.table.selected()
        if it:
            open_record_attachments(self.owner, it["record_id"], it["kind"])
            self.on_change()

    @_guard
    def open_presentation(self) -> None:
        self._run(PresentationDialog)

    @_guard
    def open_response(self) -> None:
        self._run(ResponseDialog)


class DrillDialog(QDialog):
    """قائمة العناصر التي صنعت رقمًا في اللوحة."""

    def __init__(self, parent, title: str, items: list[dict]):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1150, 560)
        self.items = items
        self.table = ItemsTable()
        self.table.load(items)
        self.table.itemDoubleClicked.connect(lambda _i: self.actions.on_double_click())
        self.actions = ItemActions(self, self.table, lambda: None)
        self.btn_export = make_button("تصدير Excel", self.export, "gray")
        self.btn_export.setEnabled(security.can("export"))
        self.actions.addWidget(self.btn_export)
        self.actions.addStretch()
        self.actions.addWidget(make_button("إغلاق", self.accept, "gray"))
        layout = QVBoxLayout(self)
        layout.addWidget(page_title(title))
        layout.addWidget(QLabel(f"العدد: {len(items)}" if items else "لا توجد عناصر."))
        layout.addWidget(self.table, 1)
        layout.addLayout(self.actions)

    @safe
    def export(self) -> None:
        path = reports.export_items(self.items, "تفاصيل المؤشر")
        info(self, f"تم التصدير بنجاح\n{path}")


def _rgba(color: str, alpha: float) -> str:
    """لون شفاف بصيغة يفهمها Qt (صيغة #RRGGBBAA في Qt هي AARRGGBB فلا نستخدمها)."""
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


ICONS = {"correspondence_وارد": "📥", "correspondence_صادر": "📤", "signal_وارد": "📥", "signal_صادر": "📤",
         "resp_required": "↩", "resp_done": "✔", "resp_pending": "⏳", "rec_wait_branch": "🏢", "rec_wait_dept": "🏬",
         "rec_wait_person": "👤", "with_attachments": "📎", "task_done": "✔", "task_pending": "⏳",
         "rtask_done": "✔", "rtask_pending": "⏳", "visit_upcoming": "📅", "visit_ongoing": "🛠",
         "visit_needs_report": "⚠", "visit_completed": "✅", "visit_followup": "🔔", "visit_nearest": "🏢", "voyage_total": "⚓", "voyage_hours": "⏱",
         "voyage_miles": "🧭", "voyage_count": "⚓", "voyage_completed": "✅", "voyage_ongoing": "🛠", "voyage_needs": "⚠", "dist_late": "📬"}


class IndicatorCard(QFrame):
    """بطاقة مؤشر مدمجة ومتوازنة: شريط لون على الجانب، أيقونة، رقم واضح، ووصف. تُضغط لفتح القائمة."""
    clicked = Signal(str)

    def __init__(self, key: str, label: str, count: int, color: str):
        super().__init__()
        self.key = key
        self.setObjectName("kpi")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("اضغط لعرض القائمة")
        self.setMinimumHeight(74)
        self.setMaximumHeight(96)
        self.setStyleSheet(f"QFrame#kpi {{ background: #ffffff; border: 1px solid #e2e8f0; border-right: 4px solid {color}; "
                           f"border-radius: 12px; }} QFrame#kpi:hover {{ background: #f8fafc; border-color: {color}; "
                           f"border-right: 4px solid {color}; }}")
        icon = QLabel(ICONS.get(key, "•")); icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(38, 38)
        icon.setStyleSheet(f"background: {_rgba(color, 0.14)}; color: {color}; border-radius: 19px; font-size: 17px; font-weight: bold;")
        number = QLabel(str(count))
        number.setStyleSheet("font-size: 24px; font-weight: bold; color: #0f172a;")
        text = QLabel(label); text.setWordWrap(True)
        text.setStyleSheet("font-size: 12px; font-weight: bold; color: #475569;")
        col = QVBoxLayout(); col.setSpacing(2); col.setContentsMargins(0, 0, 0, 0); col.addWidget(number); col.addWidget(text)
        row = QHBoxLayout(self); row.setContentsMargins(12, 8, 12, 8); row.setSpacing(10)
        row.addWidget(icon); row.addLayout(col, 1)

    def mousePressEvent(self, event) -> None:      # noqa: N802
        self.clicked.emit(self.key)


class BarList(QFrame):
    """رسم أعمدة أفقية بدون مكتبات: كل شريحة زر قابل للضغط يفتح عناصره، وأرقامها مكتوبة (لا يعتمد على اللون وحده)."""
    drill = Signal(str, list)

    def __init__(self, title: str, data: list[dict], empty: str = "لا توجد بيانات بعد."):
        super().__init__()
        self.setObjectName("card")
        layout = QVBoxLayout(self); layout.setContentsMargins(16, 12, 16, 14)
        head = QLabel(title); head.setObjectName("sectionTitle")
        layout.addWidget(head)
        self.setMinimumHeight(110 + 38 * len(data) if data else 100)
        if not data:
            note = QLabel(empty); note.setObjectName("pageSub")
            layout.addWidget(note); layout.addStretch()
            return
        peak = max(sum(v for _n, _c, v, _i in d["series"]) for d in data) or 1
        if len(data[0]["series"]) > 1:
            legend = "   ".join(f"<span style='color:{c}'>■</span> {n}" for n, c, _v, _i in data[0]["series"])
            lab = QLabel(legend); lab.setObjectName("pageSub")
            layout.addWidget(lab)
        grid = QGridLayout(); grid.setHorizontalSpacing(10); grid.setVerticalSpacing(6)
        for row, d in enumerate(data):
            name = QLabel(d["label"]); name.setMinimumWidth(140); name.setMinimumHeight(30)
            name.setStyleSheet("font-weight: bold; color: #334155;")
            name.setToolTip(rich_tip(d["label"]))
            grid.addWidget(name, row, 0)
            bar = QHBoxLayout(); bar.setSpacing(2)
            used = 0
            for sname, color, value, items in d["series"]:
                if not value:
                    continue
                b = QPushButton(str(value)); b.setFixedHeight(28)
                b.setToolTip(f"{sname}: {value} — اضغط للعرض")
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(f"QPushButton {{ background: {color}; color: white; border: none; border-radius: 7px; "
                                f"padding: 2px; font-weight: bold; }} QPushButton:hover {{ background: {_rgba(color, 0.8)}; }}")
                b.clicked.connect(lambda _c=False, t=f"{d['label']} — {sname}", it=items: self.drill.emit(t, it))
                bar.addWidget(b, value)
                used += value
            bar.addStretch(max(peak - used, 0) or 0)
            grid.addLayout(bar, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid); layout.addStretch()


class DashboardPage(QWidget):
    """الصفحة الرئيسية: الوحدتان، المؤشرات، الرسوم، وكلها تتأثر بالفلاتر (الفرع والقسم والضابط ظاهرة)."""
    open_module = Signal(str)
    open_voyages = Signal(str)       # «stats» لإحصاءات الطلعات أو مفتاح حالة الطلعة
    open_dist_pending = Signal()     # «التوزيعات الإلكترونية المتأخرة»: صفحة التوزيعات بمرشّح غير المؤكَّد
    open_visits = Signal(str)        # تبويب الزيارات المطلوب (upcoming/ongoing/needs_report/completed/followup) أو visit:<id>

    GROUPS = [
        ("السجلات (عدد سجلات)", ["correspondence_وارد", "correspondence_صادر", "signal_وارد", "signal_صادر",
                                 "resp_required", "resp_done", "resp_pending", "with_attachments"], 4),
        ("العرض على الأفرع والأقسام والضباط", ["rec_wait_branch", "rec_wait_dept", "rec_wait_person",
                                               "task_done", "task_pending"], 5),
        ("الرد — كل فرع / قسم / ضابط مسؤول عن الرد = مهمة", ["rtask_done", "rtask_pending"], 4),
    ]

    SECTIONS = [("overview", "🏠  العرض العام"), ("correspondence", "📨  المكاتبات"), ("signal", "📡  الإشارات"),
                ("visits", "🏢  الزيارات"), ("voyages", "⚓  طلعات الإبحار"), ("branches", "🏬  الأفرع"), ("entities", "🏛  الجهات")]
    RECORD_SECTIONS = ("overview", "correspondence", "signal", "branches", "entities")      # أقسام تتأثر بفلاتر السجلات
    KIND_PREFIXES = ("correspondence_", "signal_")

    def __init__(self):
        super().__init__()
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: self.refresh())       # نطاق العرض الموحّد (الزر في الشريط العلوي المشترك)
        self.setObjectName("page")
        self.dash: dict = {}
        self.sel_branch: int | None = None             # الفرع/الجهة المختاران في قسمي الأفرع والجهات
        self.sel_entity: int | None = None
        self.panel = FilterPanel("", kind_selector=True, dashboard=True)
        self.panel.changed.connect(self.refresh)
        self.seen_bar = SeenBar()
        self.seen_bar.changed.connect(self.refresh)
        self.nav = SegmentBar(self.SECTIONS, "overview")                       # التنقل بين أقسام اللوحة (قسم واحد في كل مرة)
        self.nav.changed.connect(self.refresh)
        self.body = QVBoxLayout(); self.body.setSpacing(14)
        inner = QWidget(); inner.setObjectName("page"); inner.setLayout(self.body)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        top = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("اختر قسمًا لعرض معلوماته فقط، أو ابدأ من العرض العام. اضغط أي رقم لعرض تفاصيله"); sub.setObjectName("pageSub")
        titles.addWidget(page_title("لوحة المعلومات")); titles.addWidget(sub)
        top.addLayout(titles); top.addStretch()
        self.btn_filters = make_button("🔎  فلاتر", self._toggle_filters, "gray")
        top.addWidget(self.btn_filters)
        refresh_btn = make_button("تحديث", self.refresh, "gray"); refresh_btn.setToolTip(REFRESH_TIP)
        top.addWidget(refresh_btn)
        self.btn_export = make_button("تصدير الملخص", self.export, "gray")
        self.btn_export.setEnabled(security.can("export"))
        top.addWidget(self.btn_export)
        self.panel_card = make_card(); cl = QVBoxLayout(self.panel_card); cl.setContentsMargins(14, 12, 14, 12); cl.addWidget(self.panel)
        self.panel_card.setVisible(False)                                      # الفلاتر مطوية افتراضيًا لتخفيف الزحام
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 12, 18, 12); layout.setSpacing(10)
        layout.addLayout(top); layout.addWidget(self.nav); layout.addWidget(self.seen_bar); layout.addWidget(self.panel_card)
        layout.addWidget(scroll, 1)

    def _toggle_filters(self) -> None:
        self.panel_card.setVisible(not self.panel_card.isVisible())

    def _clear(self) -> None:
        """يفصل العناصر القديمة فورًا (بدون انتظار deleteLater) حتى لا تتراكب على الجديدة."""
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()

    @safe
    def refresh(self) -> None:
        section = self.nav.value()
        record_view = section in self.RECORD_SECTIONS
        self.btn_filters.setVisible(record_view)
        if not record_view:
            self.panel_card.setVisible(False)
        self.seen_bar.setVisible(section in ("overview", "correspondence", "signal"))
        self._clear()
        if section == "visits":                                  # أقسام لا تتأثر بفلاتر السجلات: بلا حساب للوحة السجلات
            self.body.addWidget(self._header("🏢  الزيارات", lambda: self.open_visits.emit("all"), "فتح صفحة الزيارات"))
            self._visit_group()
            self.body.addStretch()
            return
        if section == "voyages":
            self.body.addWidget(self._header("⚓  طلعات الإبحار", lambda: self.open_voyages.emit("all"), "فتح صفحة الطلعات"))
            self._voyage_group()
            stats = make_button("📊  الإحصاءات التفصيلية للطلعات (فترات ورسوم)", lambda: self.open_voyages.emit("stats"), "gray")
            self.body.addWidget(stats)
            self.body.addStretch()
            return
        self.panel.reload_lists()
        f = self.panel.filters()
        if section in ("correspondence", "signal"):
            f.kind = section
        if section == "branches" and self.sel_branch:
            f.branch_id = self.sel_branch
        counts = {"unseen": 0, "seen": 0, "all": 0}
        if self.seen_bar.isVisibleTo(self):
            for kind in ([f.kind] if f.kind else list(sv.KINDS)):          # أعداد شريط الاطلاع (بنفس الفلاتر)
                c = reports.seen_counts(f, kind)
                for k in counts:
                    counts[k] += c[k]
            self.seen_bar.set_counts(counts)
            f.seen = self.seen_bar.value()
        self.dash = reports.dashboard(f)
        ind, charts = self.dash["indicators"], self.dash["charts"]
        if section == "overview":
            self._overview(ind)
        elif section in ("correspondence", "signal"):
            self._records_section(section, ind, charts)
        elif section == "branches":
            self._branches_section(ind, charts)
        else:
            self._entities_section(f, charts)
        self.body.addStretch()

    # ---------------------------------------------------------------- مكوّنات الأقسام
    def _header(self, title: str, open_page=None, open_caption: str = "") -> QWidget:
        """رأس القسم: العنوان + فتح صفحته الكاملة + زر واضح للعودة إلى العرض العام."""
        row = QHBoxLayout(); lab = QLabel(title); lab.setObjectName("sectionTitle")
        row.addWidget(lab); row.addStretch()
        if open_page:
            row.addWidget(make_button(f"{open_caption}  ←", lambda _c=False: open_page(), "gray"))
        row.addWidget(make_button("↩  العودة إلى العرض العام", lambda _c=False: self.nav.set_value("overview"), "gray"))
        holder = QWidget(); holder.setLayout(row)
        return holder

    def _cards(self, specs: list[tuple], per_row: int) -> QWidget:
        """شبكة بطاقات مؤشرات: (مفتاح، نص، قيمة، لون، إجراء عند الضغط)."""
        grid = QGridLayout(); grid.setSpacing(12)
        for i, (key, label, value, color, action) in enumerate(specs):
            card = IndicatorCard(key, label, value, color)
            card.clicked.connect(lambda _k, a=action: a())
            grid.addWidget(card, i // per_row, i % per_row)
        holder = QWidget(); holder.setLayout(grid)
        return holder

    def _indicator_specs(self, ind: dict, keys: list[str]) -> list[tuple]:
        return [(k, ind[k]["label"], len(ind[k]["items"]), ind[k]["color"], lambda k=k, ind=ind: self.show_items(ind[k]["label"], ind[k]["items"]))
                for k in keys]

    def _groups(self, ind: dict, kind: str | None = None) -> None:
        """مجموعات مؤشرات السجلات (السجلات، العرض، الرد). مع kind: تُستبعد مؤشرات النوع الآخر."""
        for title, keys, per_row in self.GROUPS:
            keys = [k for k in keys if not k.startswith(self.KIND_PREFIXES) or kind is None or k.startswith(kind + "_")]
            if not keys:
                continue
            lab = QLabel(title); lab.setObjectName("sectionTitle")
            self.body.addWidget(lab)
            self.body.addWidget(self._cards(self._indicator_specs(ind, keys), per_row))

    def _chart_grid(self, pairs: list[tuple]) -> None:
        grid = QGridLayout(); grid.setSpacing(12)
        for i, (title, data) in enumerate(pairs):
            chart = BarList(title, data)
            chart.drill.connect(self.show_items)
            grid.addWidget(chart, i // 2, i % 2)
        holder = QWidget(); holder.setLayout(grid)
        self.body.addWidget(holder)

    def _overview(self, ind: dict) -> None:
        """العرض العام المبسَّط: بطاقة لكل قسم بأهم أرقامه (اضغط للدخول إليه) + ما يحتاج انتباهك الآن."""
        from . import visits as vs
        from . import voyages as vo
        summ, life = vs.summary(scoped=True), vo.statistics("all", scoped=True)["lifetime"]
        n = lambda k: len(ind[k]["items"])                                    # noqa: E731
        from . import distribution
        late_dist = len(distribution.group_followup(distribution.pending_followup()))      # توزيعات إلكترونية بانتظار التأكيد (بنطاق العرض الحالي)
        tiles = QHBoxLayout(); tiles.setSpacing(10)
        for key, title, line, c1, c2 in (
                ("correspondence", "📨  المكاتبات", f"وارد {n('correspondence_وارد')}  |  صادر {n('correspondence_صادر')}", "#1d4ed8", "#1e3a8a"),
                ("signal", "📡  الإشارات", f"وارد {n('signal_وارد')}  |  صادر {n('signal_صادر')}", "#6d28d9", "#4c1d95"),
                ("visits", "🏢  الزيارات", f"قادمة {len(summ['upcoming'])}  |  جارية {len(summ['ongoing'])}  |  تحتاج تقريرًا {len(summ['needs_report'])}", "#0f766e", "#134e4a"),
                ("voyages", "⚓  طلعات الإبحار", f"جارية {life['by_state'][vo.ONGOING]}  |  تحتاج استكمال {life['by_state'][vo.NEEDS_COMPLETION]}  |  الإجمالي {life['count']}", "#0369a1", "#075985")):
            b = QPushButton(f"{title}\n{line}"); b.setMinimumHeight(72); b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c1}, stop:1 {c2}); "
                            f"color: white; font-size: 14px; border-radius: 12px; padding: 6px 10px; }} QPushButton:hover {{ background: {c2}; }}")
            b.clicked.connect(lambda _c=False, k=key: self.nav.set_value(k))
            tiles.addWidget(b)
        holder = QWidget(); holder.setLayout(tiles)
        self.body.addWidget(holder)
        lab = QLabel("يحتاج انتباهك الآن"); lab.setObjectName("sectionTitle")
        self.body.addWidget(lab)
        self.body.addWidget(self._cards([
            ("resp_pending", ind["resp_pending"]["label"], n("resp_pending"), ind["resp_pending"]["color"],
             lambda: self.show_items(ind["resp_pending"]["label"], ind["resp_pending"]["items"])),
            ("visit_needs_report", "زيارات انتهت ولم يُسجَّل تقريرها", len(summ["needs_report"]), "#c62828",
             lambda: self.open_visits.emit("needs_report")),
            ("voyage_needs", "طلعات تحتاج استكمال", life["by_state"][vo.NEEDS_COMPLETION], "#c62828",
             lambda: self.open_voyages.emit(vo.NEEDS_COMPLETION)),
            ("task_pending", "متأخرات في الاطلاع (عرض لم يتم)", n("task_pending"), "#d97706",
             lambda: self.show_items(ind["task_pending"]["label"], ind["task_pending"]["items"])),
            ("dist_late", "توزيعات بانتظار التأكيد", late_dist, "#c62828",
             lambda: self.open_dist_pending.emit())], 5))

    def _records_section(self, kind: str, ind: dict, charts: dict) -> None:
        name = "المكاتبات" if kind == "correspondence" else "الإشارات"
        self.body.addWidget(self._header(("📨  " if kind == "correspondence" else "📡  ") + name,
                                         lambda: self.open_module.emit(kind), f"فتح صفحة {name}"))
        self._groups(ind, kind)
        pairs = [("الوارد والصادر شهريًا", charts["monthly"]), ("أكثر الجهات الوارد منها", charts["origin"]),
                 ("أكثر الجهات الصادر لها", charts["recipient"]), ("العرض حسب الفرع (مهام)", charts["branch"]),
                 ("العرض حسب القسم (مهام)", charts["department"]), ("العرض حسب الضابط (مهام)", charts["person"])]
        self._chart_grid(pairs)

    def _picker(self, kind: str, placeholder: str, current: int | None, on_pick) -> QComboBox:
        combo = QComboBox(); combo.setMinimumWidth(260); combo.setMinimumHeight(36)
        combo.addItem(placeholder, None)
        for o in sv.lookup_list(kind, active_only=False):
            combo.addItem(o.name + ("" if o.is_active else " (موقوف)"), o.id)
        combo.setCurrentIndex(max(combo.findData(current), 0))
        combo.currentIndexChanged.connect(lambda _i: on_pick(combo.currentData()))
        return combo

    def _pick_branch(self, value) -> None:
        self.sel_branch = value
        self.refresh()

    def _pick_entity(self, value) -> None:
        self.sel_entity = value
        self.refresh()

    def _branches_section(self, ind: dict, charts: dict) -> None:
        self.body.addWidget(self._header("🏬  الأفرع"))
        row = QHBoxLayout(); lab = QLabel("اختر الفرع:"); lab.setObjectName("fieldLabel")
        row.addWidget(lab); row.addWidget(self._picker("branch", "— كل الأفرع —", self.sel_branch, self._pick_branch)); row.addStretch()
        if self.sel_branch:
            row.addWidget(make_button("إلغاء اختيار الفرع", lambda _c=False: self._pick_branch(None), "gray"))
        holder = QWidget(); holder.setLayout(row); self.body.addWidget(holder)
        if self.sel_branch:                                       # مؤشرات الفرع المختار (اللوحة محسوبة بفلتر الفرع)
            self._groups(ind)
            self._chart_grid([("الوارد والصادر شهريًا (الفرع)", charts["monthly"]), ("العرض حسب القسم (الفرع)", charts["department"]),
                              ("العرض حسب الضابط (الفرع)", charts["person"])])
        else:
            hint = QLabel("اختر فرعًا لعرض مؤشراته، أو اضغط أي عمود في الرسوم لعرض سجلاته."); hint.setObjectName("pageSub")
            self.body.addWidget(hint)
            self._chart_grid([("العرض حسب الفرع (مهام)", charts["branch"]), ("العرض حسب القسم (مهام)", charts["department"]),
                              ("العرض حسب الضابط (مهام)", charts["person"])])

    def _entities_section(self, f: reports.Filters, charts: dict) -> None:
        import dataclasses
        self.body.addWidget(self._header("🏛  الجهات"))
        row = QHBoxLayout(); lab = QLabel("اختر الجهة:"); lab.setObjectName("fieldLabel")
        row.addWidget(lab); row.addWidget(self._picker("entity", "— كل الجهات —", self.sel_entity, self._pick_entity)); row.addStretch()
        if self.sel_entity:
            row.addWidget(make_button("إلغاء اختيار الجهة", lambda _c=False: self._pick_entity(None), "gray"))
        holder = QWidget(); holder.setLayout(row); self.body.addWidget(holder)
        if self.sel_entity:
            e = self.sel_entity
            d_in = reports.dashboard(dataclasses.replace(f, origin_entity_id=e))["indicators"]        # ما ورد من هذه الجهة
            d_to = reports.dashboard(dataclasses.replace(f, intended_entity_id=e))["indicators"]       # ما ورد موجَّهًا إليها
            d_out = reports.dashboard(dataclasses.replace(f, outgoing_entity_id=e))["indicators"]      # ما صدر إليها
            lab = QLabel("الوارد من هذه الجهة"); lab.setObjectName("sectionTitle"); self.body.addWidget(lab)
            self.body.addWidget(self._cards(self._indicator_specs(d_in, ["correspondence_وارد", "signal_وارد", "resp_required", "resp_done", "resp_pending"]), 5))
            lab = QLabel("الوارد إلى هذه الجهة"); lab.setObjectName("sectionTitle"); self.body.addWidget(lab)
            self.body.addWidget(self._cards(self._indicator_specs(d_to, ["correspondence_وارد", "signal_وارد"]), 5))
            lab = QLabel("الصادر إلى هذه الجهة"); lab.setObjectName("sectionTitle"); self.body.addWidget(lab)
            self.body.addWidget(self._cards(self._indicator_specs(d_out, ["correspondence_صادر", "signal_صادر"]), 5))
        else:
            hint = QLabel("اختر جهة لعرض ما ورد منها وما ورد إليها وما صدر إليها، أو اضغط أي عمود في الرسوم."); hint.setObjectName("pageSub")
            self.body.addWidget(hint)
            self._chart_grid([("أكثر الجهات الوارد منها", charts["origin"]), ("أكثر الجهات الصادر لها", charts["recipient"])])

    def _voyage_group(self) -> None:
        """مؤشرات طلعات الإبحار (إجماليات كل التاريخ + الجارية وما يحتاج استكمال)؛ لا تتأثر بفلاتر السجلات."""
        from . import voyages as vo
        from .ui_voyages import num_text
        life = vo.statistics("all", scoped=True)["lifetime"]
        lab = QLabel("طلعات الإبحار (إجماليات كل التاريخ)"); lab.setObjectName("sectionTitle")
        self.body.addWidget(lab)
        grid = QGridLayout(); grid.setSpacing(12)
        specs = (("voyage_total", "إجمالي عدد الطلعات", str(life["count"]), "stats", "#1d4ed8"),
                 ("voyage_hours", "إجمالي ساعات الإبحار", num_text(life["hours"]), "stats", "#0f766e"),
                 ("voyage_miles", "إجمالي الأميال البحرية", num_text(life["miles"]), "stats", "#6d28d9"),
                 ("voyage_ongoing", "طلعات جارية", str(life["by_state"][vo.ONGOING]), vo.ONGOING, "#0f766e"),
                 ("voyage_needs", "طلعات تحتاج استكمال", str(life["by_state"][vo.NEEDS_COMPLETION]), vo.NEEDS_COMPLETION, "#c62828"))
        for i, (key, label, value, target, color) in enumerate(specs):
            card = IndicatorCard(key, label, value, color)
            card.clicked.connect(lambda _k, t=target: self.open_voyages.emit(t))
            grid.addWidget(card, 0, i)
        holder = QWidget(); holder.setLayout(grid)
        self.body.addWidget(holder)

    def _visit_group(self) -> None:
        """مؤشرات الزيارات (لا تتأثر بفلاتر السجلات): الضغط على أي مؤشر يفتح قائمة زياراته في صفحة الزيارات."""
        from . import visits as vs
        summ = vs.summary(scoped=True)
        lab = QLabel("الزيارات (لا تتأثر بالفلاتر أعلاه)"); lab.setObjectName("sectionTitle")
        self.body.addWidget(lab)
        grid = QGridLayout(); grid.setSpacing(12)
        specs = (("visit_upcoming", "الزيارات القادمة", "upcoming", "#1d4ed8"),
                 ("visit_ongoing", "الزيارات الجارية حاليًا", "ongoing", "#0f766e"),
                 ("visit_needs_report", "انتهت ولم يُسجَّل تقريرها", "needs_report", "#c62828"),
                 ("visit_completed", "الزيارات المكتملة", "completed", "#15803d"),
                 ("visit_followup", "زيارات تحتاج متابعة", "followup", "#d97706"))
        for i, (key, label, seg, color) in enumerate(specs):
            card = IndicatorCard(key, label, len(summ[seg]), color)
            card.clicked.connect(lambda _k, s=seg: self.open_visits.emit(s))
            grid.addWidget(card, 0, i)
        nearest = summ["nearest"]
        if nearest:
            st = nearest["state"]
            when = "اليوم" if st["key"] == vs.TODAY else ("غدًا" if st["days"] == 1 else f"{st['days']} يوم")
            card = IndicatorCard("visit_nearest", f"أقرب زيارة قادمة: {nearest['company']} ({fmt(nearest['start_date'])})",
                                 when, "#6d28d9")
            card.clicked.connect(lambda _k, i=nearest["id"]: self.open_visits.emit(f"visit:{i}"))
        else:
            card = IndicatorCard("visit_nearest", "أقرب زيارة قادمة: لا توجد زيارات قادمة", "—", "#6d28d9")
            card.clicked.connect(lambda _k: self.open_visits.emit("upcoming"))
        grid.addWidget(card, 1, 0, 1, 5)
        holder = QWidget(); holder.setLayout(grid)
        self.body.addWidget(holder)

    def show_indicator(self, key: str) -> None:
        v = self.dash["indicators"][key]
        self.show_items(v["label"], v["items"])

    def show_items(self, title: str, items: list) -> None:
        DrillDialog(self, title, items).exec()
        self.refresh()      # قد يكون المدير أنجز مهامًا من داخل القائمة

    @safe
    def export(self) -> None:
        if not self.dash:                                        # قسم لم تُحسب له لوحة السجلات بعد (الزيارات/الطلعات)
            self.dash = reports.dashboard(self.panel.filters())
        path = reports.export_dashboard(self.dash)
        info(self, f"تم تصدير ملخص اللوحة\n{path}")


class PendingPage(QWidget):
    """مركز المتابعة: كل سجل له بنود معلّقة في بطاقة واحدة (الرد والعرض) ومعها زر إنجاز سريع لكل بند.
    الأقدم انتظارًا أولًا، ولون مدة الانتظار يتدرج (أخضر ← كهرماني ← أحمر)."""
    PAGE = 30
    changed = Signal()
    open_distribution = Signal(str, str)      # (kind, رقم السجل): للانتقال إلى صفحة «التوزيعات الإلكترونية»

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.limit = self.PAGE
        self.panel = FilterPanel("", kind_selector=True, statuses=False)
        self.panel.changed.connect(self._reset)
        self.panel_card = make_card(); pl = QVBoxLayout(self.panel_card); pl.setContentsMargins(14, 12, 14, 12)
        pl.addWidget(self.panel)
        self.panel_card.setVisible(False)
        self.segments = SegmentBar([("all", "📋  الكل"), ("response", "↩  الردود"), ("late_reply", "⏰  ردود متأخرة"),
                                    ("present", "👁  العرض"),
                                    ("unassigned", "❓  لم يُسند"), ("dist", "📬  التوزيعات الإلكترونية"),
                                    ("visits", "🏢  زيارات تحتاج تقريرًا / متابعة"),
                                    ("voyages", "⚓  طلعات إبحار تحتاج متابعة"),
                                    ("done", "✅  مهام أنجزت")], "all")
        self.segments.changed.connect(self._reset)
        self.toggle = make_button("🔎  فلاتر", self._toggle_panel, "gray"); self.toggle.setCheckable(True)
        refresh_btn = make_button("تحديث", self._reset, "gray"); refresh_btn.setToolTip(REFRESH_TIP)
        self.btn_export = make_button("تصدير Excel", self.export, "gray")
        self.btn_export.setEnabled(security.can("export"))
        self.summary = QLabel(); self.summary.setObjectName("sectionTitle")
        self.body = QVBoxLayout(); self.body.setSpacing(10)
        inner = QWidget(); inner.setObjectName("page"); inner.setLayout(self.body)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(inner)
        top = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("لكل سجل بطاقة بما هو معلّق عليه. اضغط «تم» على البند لإنجازه مباشرة. وما أُنجز يجده في تبويب «مهام أنجزت»."); sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        titles.addWidget(page_title("مركز المتابعة")); titles.addWidget(sub)
        self.btn_report = make_button("🖨  تقرير المتابعة", self.open_report, "success")      # تقرير قابل للطباعة بالأعمال المتأخرة وغير المكتملة
        actions = QWidget(); flow = FlowLayout(actions, 0, 8, 6)                              # الأزرار تلتف تحت العنوان لو ضاق العرض
        for b in (self.toggle, refresh_btn, self.btn_report, self.btn_export):
            flow.addWidget(b)
        top.addLayout(titles, 1); top.addWidget(actions, 0, Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 12, 18, 12); layout.setSpacing(8)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)          # البطاقة تتكيّف مع العرض (التفاف النص) بدل التمرير الأفقي
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: self._reset())                    # نطاق العرض الموحّد (الزر في الشريط العلوي المشترك)
        layout.addLayout(top)
        from .ui_scope import ViewAsBanner
        layout.addWidget(ViewAsBanner())                                  # يظهر فقط أثناء «عرض حساب شخص»
        layout.addWidget(self.segments); layout.addWidget(self.panel_card)
        layout.addWidget(self.summary); layout.addWidget(self.scroll, 1)
        # قسم «التوزيعات الإلكترونية» هنا هو نفس صفحة التوزيعات المستقلة (نفس المكوّن) فيتطابق الشكل والتفاصيل تلقائيًا
        from .ui_distribution import ElectronicDistributionsPage
        self.dist_view = ElectronicDistributionsPage(embedded=True, initial_status="pending")
        self.dist_view.setVisible(False)
        layout.addWidget(self.dist_view, 1)
        self.items: list[dict] = []
        self.done_items: list[dict] = []
        from .ui_visits import VisitsPage                   # بطاقات الزيارات نفسها (استيراد متأخر)
        self.visit_helper = VisitsPage(); self.visit_helper.setParent(self); self.visit_helper.hide()
        self.visit_helper.changed.connect(self.refresh)
        from .ui_voyages import VoyagesPage as _VoyagesPage          # بطاقات الطلعات نفسها (استيراد متأخر)
        self.voyage_helper = _VoyagesPage(); self.voyage_helper.setParent(self); self.voyage_helper.hide()
        self.voyage_helper.changed.connect(self.refresh)

    def _toggle_panel(self) -> None:
        self.panel_card.setVisible(self.toggle.isChecked())

    def _reset(self) -> None:
        self.limit = self.PAGE
        self.refresh()

    @staticmethod
    def _bucket(it: dict) -> str:
        c = it["category"]
        if c == "العرض لم يُسند" or it["target"] == "لم يُحدَّد المسؤول عن الرد":
            return "unassigned"
        return "response" if (c == "الرد" or c.startswith("رد من")) else "present"

    @staticmethod
    def _age(it: dict) -> int:
        return (clock.now() - it["since"]).days if it["since"] else 0

    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()

    @safe
    def refresh(self) -> None:
        self.panel.reload_lists()
        self.items, self.done_items = reports.follow_up(self.panel.filters(), honor_view_as=True)          # «عرض حساب شخص» للمدير يسري هنا (رؤية فقط)
        seg = self.segments.value()
        n_records = len({(i["kind"], i["record_id"]) for i in self.items})
        counts = {}
        for key in ("response", "present", "unassigned"):
            counts[key] = len({(i["kind"], i["record_id"]) for i in self.items if self._bucket(i) == key})
        counts["done"] = len({(i["kind"], i["record_id"]) for i in self.done_items})
        from . import visits as vs
        from . import voyages as vo
        scoped_visits = vs.in_view_scope(vs.list_visits(), honor_view_as=True)
        needs = sorted((v for v in scoped_visits if v["state"]["key"] == vs.NEEDS_REPORT), key=lambda v: v["end_date"])
        voy_rows = sorted((d for d in vo.in_view_scope(vo.list_voyages(with_links=seg in ("all", "voyages")), honor_view_as=True) if vo.needs_followup(d)),
                          key=lambda d: (d["state"]["key"] != vo.NEEDS_COMPLETION,
                                         d["end_at"] if d["state"]["key"] == vo.NEEDS_COMPLETION else d["start_at"]))
        # قسم موحّد للزيارات: ما انتهى بلا تقرير (الأحمر أولًا، الأقدم انتهاءً) ثم الجارية/اليوم/القادمة القريبة؛ كل زيارة مرة واحدة وبحالتها الأصلية على بطاقتها
        follow_visits = sorted((v for v in scoped_visits if vs.needs_followup(v)),
                               key=lambda v: (v["state"]["key"] != vs.NEEDS_REPORT, v["end_date"] if v["state"]["key"] == vs.NEEDS_REPORT else v["start_date"]))
        counts["visits"], counts["voyages"] = len(follow_visits), len(voy_rows)
        from . import distribution as dist
        dist_rows = dist.group_followup(dist.pending_followup(honor_view_as=True))                   # سجلات توزيعات تحتاج تأكيد اطلاع (فور الإضافة، بلا مهلة؛ ضمن نطاق العرض؛ كل سجل مرة)
        counts["dist"] = len(dist_rows)
        from . import viewscope
        viewing = viewscope.view_as_info() is not None                       # التقرير والتصدير يخصان حساب المدير الفعلي لا الحساب المعروض: يُوقفان أثناء العرض
        self.btn_report.setEnabled(not viewing); self.btn_export.setEnabled(security.can("export") and not viewing)
        tip = "غير متاح أثناء «عرض حساب شخص»: يخص حسابك الفعلي. ارجع إلى «ما يخص حسابي» أو «عرض جميع البيانات»." if viewing else ""
        self.btn_report.setToolTip(tip); self.btn_export.setToolTip(tip)
        late_reply = lambda i: self._bucket(i) == "response" and i["state"] == workflow.OVERDUE      # noqa: E731
        counts["late_reply"] = len({(i["kind"], i["record_id"]) for i in self.items if late_reply(i)})
        # «الكل» = المكاتبات والإشارات + الزيارات التي تحتاج تقريرًا + طلعات الإبحار التي تحتاج متابعة. فلاتر السجلات
        # (الفرع/القسم/النوع/التاريخ...) تخص المكاتبات والإشارات فقط، فعند استعمالها تُخفى الزيارات والطلعات من «الكل».
        extras = dataclasses.replace(self.panel.filters(), scoped=False) == reports.Filters()          # نطاق العرض ليس فلترًا يختاره المستخدم
        counts["all"] = n_records + (len(needs) + len(voy_rows) + len(dist_rows) if extras else 0)
        self.segments.set_counts(counts)
        is_dist = seg == "dist"
        for w in (self.summary, self.scroll):
            w.setVisible(not is_dist)
        self.panel_card.setVisible(self.toggle.isChecked() and not is_dist)
        self.dist_view.setVisible(is_dist)
        if is_dist:
            self.dist_view.refresh()
            return
        if seg == "visits":
            self._show_visits(follow_visits)
            return
        if seg == "voyages":
            self._show_voyages(voy_rows)
            return
        if seg == "done":
            self._show_done()
            return
        shown = [i for i in self.items if seg == "all" or (late_reply(i) if seg == "late_reply" else self._bucket(i) == seg)]
        groups: dict[tuple, dict] = {}
        for it in shown:
            g = groups.setdefault((it["kind"], it["record_id"]), {"first": it, "items": []})
            g["items"].append(it)
        ordered = sorted(groups.values(), key=lambda g: -max(self._age(i) for i in g["items"]))
        show_extras = seg == "all" and extras
        self._clear()
        n_items = len(shown)
        parts = [f"{len(ordered)} سجل — {n_items} بند معلّق"] if ordered else []
        if show_extras:
            parts += ([f"{len(needs)} زيارة تحتاج تقريرًا"] * bool(needs) + [f"{len(voy_rows)} طلعة تحتاج متابعة"] * bool(voy_rows)
                      + [f"{len(dist_rows)} سجل توزيع إلكتروني يحتاج تأكيد اطلاع"] * bool(dist_rows))
        self.summary.setText(" — ".join(parts))
        if not ordered and not (show_extras and (needs or voy_rows or dist_rows)):
            empty = QLabel("👍  لا توجد بنود معلّقة تطابق اختيارك."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        if ordered and show_extras and (needs or voy_rows or dist_rows):
            self.body.addWidget(self._section_label(f"📨 المكاتبات والإشارات ({len(ordered)})"))
        for g in ordered[:self.limit]:
            self.body.addWidget(self._card(g))
        if show_extras and needs:
            self.body.addWidget(self._section_label(f"🏢 الزيارات التي تحتاج تقريرًا ({len(needs)})"))
            for v in needs[:self.limit]:
                self.body.addWidget(self._tagged("زيارة", "#6d28d9", self.visit_helper._card(v)))
        if show_extras and voy_rows:
            self.body.addWidget(self._section_label(f"⚓ طلعات الإبحار التي تحتاج متابعة ({len(voy_rows)})"))
            for d in voy_rows[:self.limit]:
                self.body.addWidget(self._tagged("طلعة إبحار", "#0f766e", self.voyage_helper.card(d)))
        if show_extras and dist_rows:
            self.body.addWidget(self._section_label(f"📬 التوزيعات الإلكترونية التي تحتاج تأكيد اطلاع ({len(dist_rows)})"))
            for r in dist_rows[:self.limit]:
                self.body.addWidget(self._tagged("توزيعة إلكترونية", "#0369a1", self._dist_card(r)))
        if len(ordered) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(ordered) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)

    def _dist_card(self, r: dict) -> QFrame:
        """بطاقة سجل له مستلمون لم يؤكدوا الاطلاع: بنفس نمط بطاقة صفحة «التوزيعات الإلكترونية» (المكوّنات المشتركة في ui_distribution)."""
        from .ui_distribution import KIND_STYLE, pill, style_pcard
        _label, color, bg = KIND_STYLE[r["kind"]]
        card = QFrame(); style_pcard(card, status_style.RED)
        lay = QVBoxLayout(card); lay.setContentsMargins(12, 8, 12, 8); lay.setSpacing(5)
        head = QHBoxLayout(); head.setSpacing(8)
        title = QLabel(f"رقم {r['number']} — {r['title']}"); title.setStyleSheet("font-size: 15px; font-weight: bold; color: #0f172a;")
        waiting = "⏳ بانتظار التأكيد منذ " + (workflow.fmt_duration(r["waiting_for"]) if r["waiting_for"] else "لحظات")
        head.addWidget(pill(r["kind_label"], bg, color)); head.addWidget(title, 1)
        head.addWidget(pill(f"👥 {len(r['recipients'])} مستلم", "#e0e7ff", "#3730a3")); head.addWidget(pill(waiting, status_style.RED))
        names = [f"{x['target_label']}: {x['target_name']}" for x in r["recipients"]]
        who = QLabel("📬  المستلمون: " + "، ".join(names[:5]) + (f" و{len(names) - 5} آخرين" if len(names) > 5 else "")); who.setWordWrap(True)
        who.setStyleSheet("font-size: 13px;")
        why = QLabel("سبب الظهور: يحتاج تأكيد اطلاع — " + r["reason"]); why.setWordWrap(True)
        why.setStyleSheet(f"color: {status_style.RED}; font-weight: bold; font-size: 13px;")
        foot = QHBoxLayout(); foot.setSpacing(8)
        sub = QLabel(f"أُضيف: {fmt(r['distributed_at'])}"); sub.setObjectName("pageSub")
        foot.addWidget(sub); foot.addStretch()
        foot.addWidget(make_button("📬 فتح في التوزيعات الإلكترونية", lambda _c=False, x=r: self.open_distribution.emit(x["kind"], str(x["number"])), "gray"))
        lay.addLayout(head); lay.addWidget(who); lay.addWidget(why); lay.addLayout(foot)
        return card

    @staticmethod
    def _section_label(text: str) -> QLabel:
        lab = QLabel(text); lab.setObjectName("sectionTitle")
        return lab

    @staticmethod
    def _tagged(text: str, color: str, card: QWidget) -> QWidget:
        """يميّز نوع العنصر (زيارة / طلعة إبحار) بشارة ملوّنة فوق بطاقته. بطاقات المكاتبات والإشارات تحمل شارة نوعها داخلها."""
        box = QWidget(); lay = QVBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(2)
        tag = QLabel(text); tag.setStyleSheet(f"background: {color}; color: white; border-radius: 9px; padding: 1px 14px; font-weight: bold;")
        lay.addWidget(tag, 0, Qt.AlignmentFlag.AlignLeading); lay.addWidget(card)
        return box

    def _more(self) -> None:
        self.limit += self.PAGE
        self.refresh()

    @staticmethod
    def _indicator(title: str, value, color: str) -> QWidget:
        box = QWidget(); lay = QVBoxLayout(box); lay.setContentsMargins(10, 4, 10, 4); lay.setSpacing(0)
        number = QLabel(str(value)); number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        number.setStyleSheet(f"font-size: 24px; font-weight: bold; color: {color};")
        label = QLabel(title); label.setAlignment(Qt.AlignmentFlag.AlignCenter); label.setStyleSheet("color: #475569;")
        lay.addWidget(number); lay.addWidget(label)
        return box

    def _show_voyages(self, rows: list[dict]) -> None:
        """طلعات الإبحار في مركز المتابعة: التي تحتاج استكمال (مع المتطلبات الناقصة) والتي اقترب موعد بدايتها."""
        self._clear()
        self.summary.setText(f"{len(rows)} طلعة تحتاج متابعة" if rows else "")
        if not rows:
            empty = QLabel("لا توجد طلعات إبحار تحتاج متابعة."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        for d in rows[:self.limit]:
            self.body.addWidget(self.voyage_helper.card(d))
        if len(rows) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(rows) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)

    def _show_visits(self, needs: list[dict]) -> None:
        """قسم موحّد: زيارات تحتاج تقريرًا (انتهت بلا تقرير نجاح، مع الجهة المسؤولة) أو متابعة (اليوم/جارية/قريبة). تختفي من القائمة بمجرد تسجيل التقرير."""
        self._clear()
        waiting = sum(1 for v in needs if v["state"]["key"] == "needs_report")
        self.summary.setText(f"{len(needs)} زيارة تحتاج تقريرًا / متابعة — منها {waiting} انتهت ولم يُسجَّل تقريرها" if needs else "")
        if not needs:
            empty = QLabel("لا توجد زيارات تحتاج تقريرًا أو متابعة."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        for v in needs[:self.limit]:
            self.body.addWidget(self.visit_helper._card(v))
        if len(needs) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(needs) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)

    def _show_done(self) -> None:
        """تبويب «مهام أنجزت»: المهام المنتهية (رد/عرض/إجراء) في بطاقات للمراجعة فقط، الأحدث إنجازًا أولًا."""
        groups: dict[tuple, dict] = {}
        for it in self.done_items:
            g = groups.setdefault((it["kind"], it["record_id"]), {"first": it, "items": []})
            g["items"].append(it)
        ordered = list(groups.values())            # الترتيب محفوظ من reports: الأحدث إنجازًا أولًا
        self._clear()
        self.summary.setText(f"{len(ordered)} سجل — {len(self.done_items)} مهمة منجزة" if ordered else "")
        if not ordered:
            empty = QLabel("لا توجد مهام منجزة تطابق اختيارك."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        for g in ordered[:self.limit]:
            self.body.addWidget(self._done_card(g))
        if len(ordered) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(ordered) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)

    def _done_card(self, g: dict) -> QFrame:
        first, items = g["first"], g["items"]
        card = DoubleClickFrame(); card.setObjectName("pcard")
        card.doubleClicked.connect(lambda i=first: self._attachments(i))                    # الضغط المزدوج يفتح المرفق
        card.setStyleSheet("QFrame#pcard { background: #f8fffb; border: 1px solid #bbf7d0; border-right: 6px solid #15803d; border-radius: 12px; }")
        lay = QVBoxLayout(card); lay.setContentsMargins(16, 12, 16, 12); lay.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(10)
        badge = QLabel("مكاتبة" if first["kind"] == "correspondence" else "إشارة")
        badge.setStyleSheet("background: #e0e7ff; color: #3730a3; border-radius: 9px; padding: 2px 10px; font-weight: bold;")
        title = QLabel(f"رقم {first['number']} — {first['title']}"); title.setStyleSheet("font-size: 15px; font-weight: bold; color: #0f172a;")
        title.setToolTip(rich_tip_text(first["title"])); title.setWordWrap(True)
        done = QLabel("✔ منجزة"); done.setStyleSheet("background: #15803d; color: white; border-radius: 9px; padding: 2px 10px; font-weight: bold;")
        head.addWidget(badge); head.addWidget(title, 1); head.addWidget(done)
        sub = QLabel((f"من: {first['party']}   |   " if first["party"] else "") + f"التاريخ: {fmt(first['date'])}")
        sub.setObjectName("pageSub")
        lay.addLayout(head); lay.addWidget(sub)
        for it in items:
            icon = "↩" if it.get("purpose") == "response" else "📋"
            what = it["category"] + (f":  {it['target']}" if it["target"] else "") + (f"  —  {it['how']}" if it.get("how") else "")
            row = QHBoxLayout(); row.setSpacing(10)
            text = QLabel(f"{icon}  {what}"); text.setStyleSheet("font-size: 14px;")
            when = fmt_dt(it["completed_at"]) if it.get("completed_at") else ""
            who = (f"{when}  بواسطة {it['completed_by']}" if it.get("completed_by") else when).strip()
            verb = "تم الرد" if it.get("purpose") == "response" else "تم الاطلاع"
            stamp = QLabel(f"✔ {verb}" + (f" — {who}" if who else "")); stamp.setStyleSheet("color: #15803d; font-weight: bold;")
            stamp.setWordWrap(True)
            row.addWidget(text, 1); row.addWidget(stamp)
            lay.addLayout(row)
        foot = QHBoxLayout(); foot.setSpacing(8)
        foot.addWidget(make_button("📎 فتح المرفق", lambda _c=False, i=first: self._attachments(i), "gray"))
        foot.addWidget(make_button("تعديل", lambda _c=False, i=first: self._open(i), "gray"))
        foot.addStretch()
        lay.addLayout(foot)
        return card

    def _card(self, g: dict) -> QFrame:
        first, items = g["first"], g["items"]
        worst = max(self._age(i) for i in items)
        color = self._late_color(items)                                  # أحمر للمتأخر وكهرماني للمعلّق؛ الأخضر للمنجز فقط
        card = DoubleClickFrame(); card.setObjectName("pcard")
        card.doubleClicked.connect(lambda i=first: self._attachments(i))                    # الضغط المزدوج يفتح المرفق
        card.setStyleSheet(f"QFrame#pcard {{ background: #ffffff; border: 1px solid #e2e8f0; border-right: 6px solid {color}; border-radius: 12px; }}")
        lay = QVBoxLayout(card); lay.setContentsMargins(12, 8, 12, 8); lay.setSpacing(5)
        head = QHBoxLayout(); head.setSpacing(10)
        badge = QLabel("مكاتبة" if first["kind"] == "correspondence" else "إشارة")
        badge.setStyleSheet("background: #e0e7ff; color: #3730a3; border-radius: 9px; padding: 2px 10px; font-weight: bold;")
        title = QLabel(f"رقم {first['number']} — {first['title']}"); title.setStyleSheet("font-size: 15px; font-weight: bold; color: #0f172a;")
        title.setToolTip(rich_tip_text(first["title"]))
        title.setWordWrap(True)
        age = QLabel(f"⏱ {worst} يوم" if worst else "⏱ اليوم")
        age.setStyleSheet(f"background: {color}; color: white; border-radius: 9px; padding: 2px 10px; font-weight: bold;")
        head.addWidget(badge); head.addWidget(title, 1); head.addWidget(age)
        sub = QLabel((f"من: {first['party']}   |   " if first["party"] else "") + f"التاريخ: {fmt(first['date'])}")
        sub.setObjectName("pageSub")
        lay.addLayout(head); lay.addWidget(sub)
        for it in sorted(items, key=lambda i: -self._age(i)):
            lay.addLayout(self._row(it))
        foot = QHBoxLayout(); foot.setSpacing(8)
        foot.addWidget(make_button("📎 فتح المرفق", lambda _c=False, i=first: self._attachments(i), "gray"))
        foot.addWidget(make_button("تعديل", lambda _c=False, i=first: self._open(i), "gray"))
        foot.addStretch()
        lay.addLayout(foot)
        return card

    LATE_RED, PENDING_AMBER, DONE_GREEN = "#dc2626", "#b45309", "#15803d"

    def _is_late(self, it: dict) -> bool:
        """متأخر = تجاوز الموعد، أو معلّق منذ أسبوع فأكثر. المعلّق غير المتأخر كهرماني (لا أخضر): الأخضر لما تم إنجازه فقط."""
        return it["state"] == workflow.OVERDUE or self._age(it) >= 7

    def _late_color(self, items) -> str:
        return self.LATE_RED if any(self._is_late(i) for i in items) else "#d97706"

    def _row(self, it: dict) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(10)
        bucket = self._bucket(it)
        icon = {"response": "↩", "present": "📋", "unassigned": "❓"}[bucket]
        what = it["category"] if bucket != "unassigned" else it["category"] + (" — " + it["target"] if it["target"] else "")
        text = QLabel(f"{icon}  {what}" + (f":  {it['target']}" if bucket != "unassigned" and it["target"] else ""))
        text.setStyleSheet("font-size: 14px;"); text.setWordWrap(True); text.setMinimumWidth(0)
        late = self._is_late(it)
        # نص صريح بالحالة (لا يعتمد على اللون وحده): لم يتم الرد / لم يتم الاطلاع (العرض) / لم يُسند
        label = {"response": "لم يتم الرد", "present": "لم يتم الاطلاع", "unassigned": "لم يُسند بعد"}[bucket]
        wait = QLabel(("⛔ " if late else "⏳ ") + label + f" — منذ {it['overdue'] or 'لحظات'}" + ("  (متأخر عن الموعد)" if it["state"] == workflow.OVERDUE else ""))
        wait.setStyleSheet(f"color: {self.LATE_RED if late else self.PENDING_AMBER}; font-weight: bold;")
        wait.setWordWrap(True)
        row.addWidget(text, 1); row.addWidget(wait)
        if bucket == "response":
            b = make_button("✔  تم الرد", lambda _c=False, i=it: self._reply(i), "success")
            b.setEnabled(security.can("complete_response") and bool(it.get("task_id")))
            row.addWidget(b)
        elif bucket == "present":
            b = make_button("✔  تم العرض", lambda _c=False, i=it: self._present(i), "success")
            b.setEnabled(security.can("complete_workflow") and bool(it.get("task_id")))
            row.addWidget(b)
        else:
            row.addWidget(make_button("تحديد...", lambda _c=False, i=it: self._open(i), "orange"))
        return row

    @safe
    def _reply(self, it: dict) -> None:
        label, _, name = it["target"].partition(": ")
        task = {"id": it["task_id"], "target_label": label, "name": name}
        if complete_reply_flow(self, task, it["record_id"], it["kind"]):
            self.refresh(); self.changed.emit()

    @safe
    def _present(self, it: dict) -> None:
        if ask(self, f"تعليم «تم العرض» على {it['target']}؟"):
            sv.complete_presentation(it["task_id"])
            self.refresh(); self.changed.emit()

    @safe
    def _open(self, it: dict) -> None:
        CorrespondenceDialog(self.window(), it["record_id"], it["kind"]).exec()
        self.refresh(); self.changed.emit()

    @safe
    def _attachments(self, it: dict) -> None:
        open_record_attachments(self, it["record_id"], it["kind"])

    @safe
    def open_report(self) -> None:
        from .ui_follow_report import FollowReportDialog
        FollowReportDialog(self.window()).exec()

    @safe
    def export(self) -> None:
        if self.segments.value() == "dist":
            self.dist_view.export()
            return
        if self.segments.value() in ("visits", "voyages"):
            info(self, "التصدير غير متاح لهذا التبويب. استخدم صفحة «الزيارات» أو «طلعات الإبحار».")
            return
        if self.segments.value() == "done":
            if not self.done_items:
                info(self, "لا توجد بيانات لتصديرها.")
                return
            info(self, f"تم التصدير بنجاح\n{reports.export_done_items(self.done_items)}")
            return
        if not self.items:
            info(self, "لا توجد بيانات لتصديرها.")
            return
        path = reports.export_items(self.items, "مركز المتابعة")
        info(self, f"تم التصدير بنجاح\n{path}")


def rich_tip_text(text: str) -> str:
    from .ui import rich_tip
    return rich_tip(text)


class NotificationsPage(QWidget):
    """الإشعارات: ما أضافه الآخرون (مكاتبات وإشارات جديدة)، والردود التي تمت، وتنبيهات الزيارات والطلعات. غير المقروء بخط عريض."""
    unread_changed = Signal()
    COLS = ["", "الإشعار", "بواسطة", "الوقت"]

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.items: list[dict] = []
        self.segments = SegmentBar([("all", "🔔  الكل"), ("new", "🆕  جديدة"), ("replied", "↩  ردود")], "all")
        self.segments.changed.connect(self.refresh)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(False); self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False); self.table.verticalHeader().setDefaultSectionSize(46)
        self._table_ctrl = ui_table.configure_table(
            self.table, "notifications", {0: 46, 1: 480, 2: 140, 3: 160},
            default_sort=(3, True), stretch_last=False,
        )
        self.table.itemDoubleClicked.connect(lambda _i: self.open_item())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Return"), self.table, activated=self.open_item, context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Enter"), self.table, activated=self.open_item, context=Qt.ShortcutContext.WidgetShortcut)
        self.summary = QLabel(); self.summary.setObjectName("sectionTitle")
        refresh_btn = make_button("تحديث", self.refresh, "gray"); refresh_btn.setToolTip(REFRESH_TIP)
        top = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("ما حدث من الآخرين: مكاتبات وإشارات جديدة، وردود تمت. اضغط مرتين على الإشعار لفتح مرفق السجل."); sub.setObjectName("pageSub")
        titles.addWidget(page_title("الإشعارات")); titles.addWidget(sub)
        top.addLayout(titles); top.addStretch()
        top.addWidget(make_button("✔  تعليم الكل كمقروء", self.mark_all, "success")); top.addWidget(refresh_btn)
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: (self.refresh(), self.unread_changed.emit()))
        row = QHBoxLayout()
        row.addWidget(make_button("📎 فتح المرفق", self.open_item, "success"))
        row.addWidget(make_button("✔ تعليم الإشعار كمقروء", self.mark_one, "gray"))
        row.addWidget(make_button("تعديل السجل", self.edit_item, "gray")); row.addStretch()
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 12, 18, 12); layout.setSpacing(10)
        layout.addLayout(top); layout.addWidget(self.segments); layout.addWidget(self.summary)
        layout.addWidget(self.table, 1); layout.addLayout(row)

    @safe
    def refresh(self) -> None:
        all_items = [n for n in sv.notifications(200) if n.get("type") != "seen"]
        seg = self.segments.value()
        self.items = [n for n in all_items if seg == "all" or n["type"] == seg]
        unread = sum(1 for n in all_items if n["unread"])
        self.summary.setText(f"{unread} إشعار غير مقروء" if unread else "لا توجد إشعارات جديدة 👍")
        # العدادات تعكس غير المقروء فقط لكل تبويب فتتصفر تلقائيًا عند «تعليم الكل كمقروء» دون حذف السجلات
        self.segments.set_counts({
            "all": unread,
            "new": sum(1 for n in all_items if n["type"] == "new" and n["unread"]),
            "replied": sum(1 for n in all_items if n["type"] == "replied" and n["unread"]),
        })
        bold = QFont(); bold.setBold(True)
        with self._table_ctrl.populating():
            self.table.setRowCount(len(self.items))
            for i, n in enumerate(self.items):
                cells = [
                    (n["icon"], ui_table.sort_key_text(n["icon"])),
                    (n["text"], ui_table.sort_key_text(n["text"])),
                    (n["who"], ui_table.sort_key_text(n["who"])),
                    (fmt_dt(n["when"]), ui_table.sort_key_date(n["when"])),
                ]
                for j, (v, sk) in enumerate(cells):
                    cell = ui_table.make_item(v, sk, Qt.AlignmentFlag.AlignCenter if j == 0 else None,
                                              user_data=i if j == 0 else None)
                    if n["unread"]:
                        cell.setFont(bold); cell.setBackground(QColor("#eff6ff"))
                    if j == 1:
                        cell.setToolTip(rich_tip_text(v))
                    self.table.setItem(i, j, cell)
        self.unread_changed.emit()

    def _selected_item(self) -> dict | None:
        r = self.table.currentRow()
        if r < 0 or r >= self.table.rowCount():
            info(self, "اختر إشعارًا من القائمة أولًا.")
            return None
        first = self.table.item(r, 0)
        idx = first.data(Qt.ItemDataRole.UserRole) if first is not None else r
        if idx is None or idx < 0 or idx >= len(self.items):
            info(self, "اختر إشعارًا من القائمة أولًا.")
            return None
        return self.items[idx]

    def _context_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        self.table.selectRow(idx.row())
        menu = QMenu(self)
        menu.addAction("📎  فتح المرفق / التفاصيل", self.open_item)
        menu.addAction("✔  تعليم الإشعار كمقروء", self.mark_one)
        menu.addAction("✏  تعديل السجل", self.edit_item)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    @safe
    def mark_one(self) -> None:
        r = self.table.currentRow()
        n = self._selected_item()
        if n is None:
            return
        sv.mark_notification_read(n["id"])
        self.refresh()
        toast(self, "تم تعليم الإشعار كمقروء")
        if 0 <= r < self.table.rowCount():
            self.table.selectRow(r)

    @safe
    def mark_all(self) -> None:
        sv.mark_notifications_read()
        self.refresh()
        toast(self, "تم تعليم جميع الإشعارات كمقروءة")

    @safe
    def open_item(self) -> None:
        n = self._selected_item()
        if n is None:
            return
        if n["kind"] == "visit":                              # تنبيه زيارة: يفتح الزيارة بسجلاتها
            self.window().open_visit(n["record_id"])
            return
        if n["kind"] == "voyage":                             # تنبيه طلعة: يفتح تفاصيلها
            from .ui_voyages import VoyageDetailsDialog
            VoyageDetailsDialog(self.window(), n["record_id"]).exec()
            self.refresh()
            return
        open_record_attachments(self.window(), n["record_id"], n["kind"])
        self.refresh()

    @safe
    def edit_item(self) -> None:
        n = self._selected_item()
        if n is None:
            return
        if n["kind"] == "visit":
            from .ui_visits import VisitDialog
            if VisitDialog(self.window(), n["record_id"]).exec():
                self.refresh()
            return
        if n["kind"] == "voyage":
            from .ui_voyages import VoyageDialog
            if VoyageDialog(self.window(), n["record_id"]).exec():
                self.refresh()
            return
        CorrespondenceDialog(self.window(), n["record_id"], n["kind"]).exec()
        self.refresh()
