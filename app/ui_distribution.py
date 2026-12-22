"""واجهة التوزيعات الإلكترونية: صفحة واحدة (مستقلة، وتُضمَّن كما هي في قسم «التوزيعات الإلكترونية» بمركز المتابعة) لعرض المستلمين وحالاتهم وفتح
المرفق ثم تأكيد الاطلاع. كل فحص الصلاحية في distribution.py (طبقة الخدمات)؛ الواجهة تعرض فقط."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import dist_rules, distribution, security, services as sv, status_style, workflow
from .ui import (DateRangeFilter, FlowLayout, SegmentBar, _combo, ask, color_item, fmt_dt, info, make_button, make_card, page_title, safe)

# أحمر حتى تأكيد الاطلاع (فتح المرفق وحده ليس تأكيدًا)، ثم أخضر
STATUS_COLORS = {s: status_style.review_color(s) for s in (dist_rules.NEW, dist_rules.OPENED, dist_rules.CONFIRMED)}


# ====================================================================== صفحة «التوزيعات الإلكترونية» (المرحلة 3)
KIND_STYLE = {"correspondence": ("📨  مكاتبة", "#1e40af", "#dbeafe"), "signal": ("📡  إشارة", "#0f766e", "#ccfbf1")}
LATE_RED = status_style.RED


class TimelineDialog(QDialog):
    """السجل الزمني لمستلم واحد (للقراءة فقط): الإضافة، فتح المرفق، تأكيد الاطلاع (الحساب والشخص الفعلي)، الإزالة/التعديل."""
    COLS = ["الوقت", "الحدث", "الحساب", "الشخص الفعلي", "المرفق"]

    def __init__(self, parent, title: str, entries: list[dict]):
        super().__init__(parent)
        self.setWindowTitle("السجل الزمني للمستلم")
        self.resize(860, 420)
        table = QTableWidget(len(entries), len(self.COLS))
        table.setHorizontalHeaderLabels(self.COLS)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True); table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for i, e in enumerate(entries):
            for j, text in enumerate([fmt_dt(e["at"]), e["label"], e["account"] or "—", e["actor"] or "—", e["attachment"] or "—"]):
                item = QTableWidgetItem(text)
                if j == 1:
                    color_item(item, {"confirmed": status_style.GREEN, "removed": status_style.GRAY}.get(e["event"], "#1e40af"))
                table.setItem(i, j, item)
        self.table = table
        head = QLabel(title); head.setObjectName("sectionTitle"); head.setWordWrap(True)
        note = QLabel("السجل للقراءة فقط ولا يمكن تعديله أو محوه. فتح المرفق حدث مستقل عن تأكيد الاطلاع."); note.setStyleSheet("color: #475569;")
        lay = QVBoxLayout(self); lay.addWidget(head); lay.addWidget(note); lay.addWidget(table, 1)
        lay.addWidget(make_button("إغلاق", self.accept, "gray"))


def style_pcard(frame: QFrame, color: str) -> None:
    """نمط البطاقة الموحّد في مركز المتابعة (نفس بطاقات الردود والعروض والزيارات والطلعات): إطار فاتح وشريط ملوّن على اليمين."""
    frame.setObjectName("pcard")
    frame.setStyleSheet(f"QFrame#pcard {{ background: #ffffff; border: 1px solid #e2e8f0; border-right: 6px solid {color}; border-radius: 12px; }}")


def pill(text: str, bg: str, fg: str = "white") -> QLabel:
    """شارة صغيرة مدوّرة (نوع السجل / الحالة / العدد) بنفس نمط شارات بقية البطاقات."""
    lab = QLabel(text)
    lab.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 9px; padding: 1px 9px; font-weight: bold;")
    return lab


def overall_state(st: dict) -> tuple[str, str]:
    """حالة التوزيعة كلها (نص ولون) من مؤشرات مستلميها الفعّالين: لا مفهوم تأخر ولا مهلة، والتأكيد وحده ينهيها."""
    if not st["total"]:
        return "ملغاة/معدّلة", status_style.GRAY
    if not st["pending"]:
        return "✔ تم تأكيد الاطلاع", status_style.GREEN
    return f"⏳ بانتظار التأكيد ({st['pending']})", LATE_RED


class _ClickHead(QWidget):
    """رأس الكارت القابل للضغط: ضغطة واحدة = فتح المرفق وتسجيل الاطلاع (الأزرار داخله تستهلك ضغطاتها بنفسها)."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:          # noqa: N802
        hit = event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if hit:
            # إرسال الإشارة في الدورة التالية حتى لا يُحذف الكارت وهو ما زال داخل حدث الماوس
            QTimer.singleShot(0, self, self.clicked.emit)


class DistributionGroupCard(QFrame):
    """بطاقة سجل واحد (مكاتبة/إشارة) بنمط بطاقات مركز المتابعة: سطر رأس (النوع، العنوان، عدد المستلمين، الحالة) وسطر مؤشرات،
    وتفتح بزر «المستلمون» لعرض التفاصيل (بالأسماء والجدول والأزرار)."""
    COLS = ["المستلم", "الحالة", "تاريخ الإضافة", "فتح المرفق", "تأكيد الاطلاع", "الحساب المؤكِّد", "مدة الانتظار"]

    def __init__(self, group: dict, expanded: bool = False, on_change=None, view_as: bool = False):
        super().__init__()
        self.group, self.filled, self.on_change, self.view_as = group, False, on_change or (lambda: None), view_as
        self.key = (group["kind"], group["record_id"])
        label, color, bg = KIND_STYLE[group["kind"]]
        st = group["stats"]
        # حالة الحساب الحالي على هذه التوزيعة (لو موجّهة إليه): لم يتم الاطلاع (أحمر + مدة التأخير) أو تم الاطلاع (أخضر). غير ذلك: حالة التوزيعة كلها.
        mine = [r for r in group["rows"] if r.get("mine") and r["state"] != dist_rules.CANCELLED] if not view_as else []
        pending_mine = [r for r in mine if r["state"] != dist_rules.CONFIRMED]
        self.is_mine = bool(mine)
        if mine:
            state_text, state_color = ("⏳ لم يتم الاطلاع", LATE_RED) if pending_mine else ("✔ تم الاطلاع", status_style.GREEN)
            waits = [r["waiting_for"] for r in pending_mine if r.get("waiting_for")]
            delay = f"متأخر منذ {workflow.fmt_duration(max(waits))}" if waits else ""
            dates = [r["distributed_at"] for r in mine if r.get("distributed_at")]
        else:
            state_text, state_color = overall_state(st)
            delay = ""
            dates = [group["latest"]] if group.get("latest") else []
        when = min(dates) if dates else None
        style_pcard(self, state_color)
        title = QLabel(f"<b>{group['number']}</b> — {group['title']}"); title.setWordWrap(True); title.setStyleSheet("background: transparent; font-size: 15px;")
        self.toggle = QPushButton("▾  المستلمون"); self.toggle.setCheckable(True); self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.toggled.connect(self._set_open)
        self.head = _ClickHead()
        self.head.setToolTip("اضغط لفتح جميع مرفقات السجل وتسجيل اطلاعك تلقائيًا" if self.is_mine else "اضغط لفتح مرفق السجل (مشاهدة فقط: لا يُسجَّل اطلاع)")
        self.head.clicked.connect(self.open_from_card)
        top = QHBoxLayout(self.head); top.setContentsMargins(0, 0, 0, 0); top.setSpacing(8)
        top.addWidget(pill(f"{label} {group['rtype']}", bg, color)); top.addWidget(title, 1)
        if when:
            date_label = QLabel(f"تاريخ التوزيع: {when:%d/%m/%Y}"); date_label.setStyleSheet("color: #475569; background: transparent;")
            top.addWidget(date_label)
        top.addWidget(pill(f"👥 {st['total']} مستلم", "#e0e7ff", "#3730a3")); top.addWidget(pill(state_text, state_color))
        if delay:
            late = QLabel(delay); late.setStyleSheet(f"color: {LATE_RED}; font-weight: bold; background: transparent;")
            top.addWidget(late)
        top.addWidget(self.toggle)
        parts = [(f"أكّدوا الاطلاع: {st['confirmed']} / {st['total']}", status_style.GREEN if st["confirmed"] else status_style.GRAY)]
        for text, value in ((f"فتحوا ولم يؤكدوا: {st['opened']}", st["opened"]), (f"لم يفتحوا المرفق: {st['new']}", st["new"])):
            if value:
                parts.append((text, LATE_RED))
        if st["cancelled"]:
            parts.append((f"ملغاة/معدّلة: {st['cancelled']}", status_style.GRAY))
        parts.append((f"نسبة الإنجاز: {st['rate']}٪", status_style.GRAY))
        stats = QLabel("  |  ".join(f'<span style="color:{col}; font-weight:bold;">{text}</span>' for text, col in parts))
        stats.setTextFormat(Qt.TextFormat.RichText); stats.setStyleSheet("background: transparent; font-size: 13px;")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 6, 12, 6); lay.setSpacing(3)
        lay.addWidget(self.head)                             # كارت مختصر: سطر واحد (الأرقام التفصيلية داخل «المستلمون»)
        self.body = QWidget(); self.body.setVisible(False)
        self.body_lay = QVBoxLayout(self.body); self.body_lay.setContentsMargins(0, 4, 0, 0)
        self.body_lay.addWidget(stats)
        late_names = [r["target_name"] for r in group["rows"] if r["state"] in (dist_rules.NEW, dist_rules.OPENED)]
        if late_names:                             # من لم يؤكد الاطلاع بأسمائهم: في التفاصيل (عند فتح البطاقة) لتقليل ارتفاعها
            warn = QLabel("⏳ بانتظار تأكيد الاطلاع: " + "، ".join(late_names))
            warn.setStyleSheet(f"color: {LATE_RED}; font-weight: bold; background: transparent;"); warn.setWordWrap(True)
            self.body_lay.addWidget(warn)
        lay.addWidget(self.body)
        if expanded:
            self.toggle.setChecked(True)

    @safe
    def open_from_card(self) -> None:
        """ضغطة واحدة: لو التوزيعة موجّهة لحسابي: افتح جميع المرفقات، وإن نجح الفتح سُجّل اطلاعي تلقائيًا. غير ذلك: فتح عادي للمشاهدة بلا تسجيل اطلاع."""
        kind, rid = self.group["kind"], self.group["record_id"]
        win = self.window()
        on_change = self.on_change
        if not self.is_mine:
            from .ui import open_record_attachments, toast
            open_record_attachments(win, rid, kind)
            toast(win, "تم فتح المرفق للمشاهدة فقط — هذه التوزيعة غير موجّهة لحسابك المرتبط", "info")
            return
        res = distribution.open_and_confirm(kind, rid)
        sv.record_commander_view(rid, kind)
        if res.get("confirmed"):
            from .ui import toast
            cnt = res.get("opened_count", 1)
            msg = f"تم فتح جميع المرفقات ({cnt}) وتأكيد الاطلاع تلقائيًا" if cnt > 1 else "تم فتح المرفق وتأكيد الاطلاع تلقائيًا"
            toast(win, msg)
        QTimer.singleShot(0, on_change)

    def _set_open(self, on: bool) -> None:
        if on and not self.filled:
            self._fill()
        self.body.setVisible(on)
        self.toggle.setText("▴  إخفاء المستلمين" if on else "▾  المستلمون")

    def _fill(self) -> None:
        self.filled = True
        rows = self.group["rows"]
        self.rows = rows
        table = QTableWidget(len(rows), len(self.COLS))
        table.setHorizontalHeaderLabels(self.COLS)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True); table.verticalHeader().setVisible(False); table.verticalHeader().setDefaultSectionSize(34)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)       # عمود الحالة كاملًا (نصه طويل)
        for i, r in enumerate(rows):
            cancelled = r["state"] == dist_rules.CANCELLED
            status = r["state_label"]
            if cancelled and r["cancelled_at"]:
                status += f" — {fmt_dt(r['cancelled_at'])}"
            values = [f"{r['target_label']}: {r['target_name']}", status, fmt_dt(r["distributed_at"]) or "—",
                      f"{fmt_dt(r['opened_at'])} — {r['opened_by']}" if r["opened_at"] else "لم يُفتح",
                      f"{fmt_dt(r['confirmed_at'])} — {r['confirmed_by']}" if r["confirmed_at"] else "—",
                      r["confirmed_account"] or "—", workflow.fmt_duration(r["waiting_for"]) if r.get("waiting_for") else ""]
            for j, text in enumerate(values):
                item = QTableWidgetItem(text)
                if j == 1:
                    color_item(item, status_style.GRAY if cancelled else status_style.review_color(r["state"]))
                table.setItem(i, j, item)
        table.setMinimumHeight(min(360, 46 + 34 * len(rows)))
        table.itemDoubleClicked.connect(lambda _it: self.show_timeline())
        table.itemSelectionChanged.connect(self._update_buttons)
        self.table = table
        self.body_lay.addWidget(table)
        self.btn_record = make_button("📄  فتح المكاتبة / الإشارة", self.open_record, "gray")
        self.btn_open = make_button("📎  فتح مرفق محدد", self.open_attachment, "gray")
        self.btn_confirm = make_button("✅  تأكيد الاطلاع", self.confirm, "success")
        self.btn_timeline = make_button("📜  السجل الزمني", self.show_timeline, "gray")
        acts = QHBoxLayout()
        for b in (self.btn_record, self.btn_open, self.btn_timeline):
            acts.addWidget(b)
        self.btn_confirm.setVisible(False)           # التأكيد صار تلقائيًا بالضغط على الكارت (الزر محفوظ للتوافق ومخفي)
        acts.addStretch(1)
        self.body_lay.addLayout(acts)
        self._update_buttons()

    def _selected(self, silent: bool = False):
        row = self.table.currentRow() if self.filled else -1
        if 0 <= row < len(self.rows):
            return self.rows[row]
        if not silent:
            info(self, "اختر مستلمًا من الجدول أولًا.")
        return None

    def _update_buttons(self) -> None:
        r = self._selected(silent=True)
        self.btn_record.setEnabled(r is not None); self.btn_timeline.setEnabled(r is not None)
        self.btn_open.setEnabled(bool(r and r["has_attachments"]))
        self.btn_confirm.setEnabled(bool(r and r["can_confirm"]))
        tip = ""
        if r and not r["can_confirm"] and r["state"] != dist_rules.CANCELLED:
            tip = ("تم التأكيد مسبقًا." if r["state"] == dist_rules.CONFIRMED else
                   "لا يمكنك التأكيد نيابة عن غيرك: يؤكد صاحب التوزيعة (فرده/فرعه/عمله الإضافي)." if not r["mine"] else
                   "لا يوجد مرفق للسجل." if not r["has_attachments"] else "افتح المرفق من البرنامج أولًا ثم أكّد الاطلاع.")
        self.btn_confirm.setToolTip(tip)

    @safe
    def open_record(self) -> None:
        r = self._selected()
        if r:
            from .ui import CorrespondenceDialog
            CorrespondenceDialog(self.window(), r["record_id"], r["kind"]).exec()
            self.on_change()

    @safe
    def open_attachment(self) -> None:
        r = self._selected()
        if not r:
            return
        if not r["mine"]:                       # مشاهدة فقط (خارج نطاق الحساب): فتح عادي لا يُسجَّل كاطلاع
            from .ui import open_record_attachments
            open_record_attachments(self.window(), r["record_id"], r["kind"])
            return
        files = distribution.record_attachments(r["kind"], r["record_id"])
        if not files:
            info(self, "لا يوجد مرفق لهذا السجل.")
            return
        if len(files) == 1:
            att = files[0]
        else:
            name, ok = QInputDialog.getItem(self, "فتح مرفق", "اختر المرفق:", [f["name"] for f in files], 0, False)
            if not ok:
                return
            att = files[[f["name"] for f in files].index(name)]
        win = self.window()
        on_change = self.on_change
        distribution.open_distribution_attachment(r["kind"], r["record_id"], att["id"])
        sv.record_commander_view(r["record_id"], r["kind"])
        res = distribution.note_attachment_opened_ui(r["kind"], r["record_id"], att["id"])
        if res:
            from .ui import toast
            if res.get("confirmed"):
                cnt = res.get("total_count", 1)
                toast(win, f"تم فتح جميع المرفقات ({cnt}) وتأكيد الاطلاع تلقائيًا" if cnt > 1 else "تم فتح المرفق وتأكيد الاطلاع تلقائيًا")
            elif res.get("remaining"):
                toast(win, f"تم فتح {res['opened_count']} من {res['total_count']} مرفقات — افتح المتبقية ({res['remaining']}) لتأكيد الاطلاع تلقائيًا", "info")
        QTimer.singleShot(0, on_change)

    @safe
    def confirm(self) -> None:
        r = self._selected()
        if not r:
            return
        if not ask(self, f"تأكيد اطلاعك على «{r['title'] if 'title' in r else self.group['title']}» (موجّهة إلى {r['target_label']}: {r['target_name']})؟\n"
                         "يُسجَّل اسمك والوقت ولا يمكن التراجع."):
            return
        res = distribution.confirm_distribution(r["kind"], r["record_id"], r["target_type"], r["target_id"])
        info(self, f"تم تأكيد الاطلاع بواسطة {res['by']}.")
        self.on_change()

    @safe
    def show_timeline(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            info(self, "اختر مستلمًا من الجدول أولًا.")
            return
        r = self.rows[row]
        entries = distribution.target_timeline(r["kind"], r["record_id"], r["target_type"], r["target_id"], honor_view_as=True)
        TimelineDialog(self.window(), f"{r['target_label']}: {r['target_name']} — {self.group['number']} {self.group['title']}", entries).exec()


class ElectronicDistributionsPage(QWidget):
    """«التوزيعات الإلكترونية»: صفحة مستقلة لكل الأدوار. المدير يرى الكل، والمحرر/المشاهد نطاقهما فقط (الحماية في distribution.electronic_page).
    تجميع بحسب السجل، مؤشرات ونسب، فلاتر عملية، وسجل زمني للمساءلة."""
    PAGE = 40

    def __init__(self, embedded: bool = False, initial_status: str = "active"):
        super().__init__()
        self.setObjectName("page")
        self.limit = self.PAGE
        self.embedded = embedded
        self.bar = SegmentBar(list(dist_rules.PAGE_STATUSES.items()), initial_status)
        self.bar.changed.connect(self._reset)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(300); self.timer.timeout.connect(self._reset)
        self.kind = _combo([("المكاتبات والإشارات", ""), ("المكاتبات فقط", "correspondence"), ("الإشارات فقط", "signal")])
        self.number = QLineEdit(); self.number.setPlaceholderText("رقم المكاتبة أو الإشارة")
        self.text = QLineEdit(); self.text.setPlaceholderText("العنوان أو الموضوع")
        self.range = DateRangeFilter("تاريخ التوزيع")
        self.branch, self.department, self.person, self.position = QComboBox(), QComboBox(), QComboBox(), QComboBox()
        for c in (self.kind, self.branch, self.department, self.person, self.position):
            c.setMinimumWidth(170); c.currentIndexChanged.connect(lambda _i: self.timer.start())
        for e in (self.number, self.text):
            e.textChanged.connect(lambda _t: self.timer.start())
        self.range.changed.connect(lambda: self.timer.start())
        self._lists()
        panel = QWidget(); pl = QVBoxLayout(panel); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(8)
        for items in ([("الوحدة", self.kind), ("رقم السجل", self.number), ("العنوان / الموضوع", self.text)],
                      [("الفرع", self.branch), ("القسم", self.department), ("الضابط المسؤول", self.person), ("العمل الإضافي", self.position)]):
            row = QHBoxLayout()
            for label, w in items:
                box = QVBoxLayout(); box.setSpacing(3); lab = QLabel(label); lab.setObjectName("fieldLabel"); box.addWidget(lab); box.addWidget(w); row.addLayout(box, 1)
            pl.addLayout(row)
        last = QHBoxLayout(); last.addWidget(self.range); last.addStretch(1); last.addWidget(make_button("مسح الفلاتر", self.clear, "gray"))
        pl.addLayout(last)
        self.panel_card = make_card(); QVBoxLayout(self.panel_card).addWidget(panel); self.panel_card.setVisible(False)
        self.toggle = make_button("🔎  فلاتر", lambda: self.panel_card.setVisible(self.toggle.isChecked()), "gray"); self.toggle.setCheckable(True)
        self.btn_export = make_button("تصدير Excel", self.export, "gray"); self.btn_export.setEnabled(security.can("export"))
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("متابعة الاطلاع والمساءلة: لكل مكاتبة أو إشارة بطاقة بمستلميها وحالة كل مستلم. فتح جميع مرفقات السجل لحسابك يؤكّد الاطلاع تلقائيًا، وتأكيد الاطلاع لا يعني الرد.")
        sub.setObjectName("pageSub"); sub.setWordWrap(True)
        title = page_title("التوزيعات الإلكترونية")
        if embedded:                               # داخل مركز المتابعة: العنوان للقسم هناك، والباقي مطابق للصفحة المستقلة
            title.setVisible(False); sub.setVisible(False)
        titles.addWidget(title); titles.addWidget(sub)
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: self._reset())    # نطاق العرض الموحّد (الزر في الشريط العلوي المشترك)
        actions = QWidget(); flow = FlowLayout(actions, 0, 8, 6)                              # الأزرار تلتف لو ضاق العرض
        for b in (self.toggle, make_button("تحديث", self._reset, "gray"), self.btn_export):
            flow.addWidget(b)
        top = QHBoxLayout(); top.addLayout(titles, 1); top.addWidget(actions, 0, Qt.AlignmentFlag.AlignTop)
        self.cards = QHBoxLayout()
        self.progress = QProgressBar(); self.progress.setRange(0, 100); self.progress.setMinimumHeight(22); self.progress.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary = QLabel(); self.summary.setObjectName("sectionTitle")
        self.body = QVBoxLayout(); self.body.setSpacing(10)
        inner = QWidget(); inner.setObjectName("page"); inner.setLayout(self.body)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame); self.scroll.setWidget(inner)
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 12, 18, 12); lay.setSpacing(10)
        lay.addLayout(top)
        if not embedded:                                               # داخل مركز المتابعة يظهر الشريط هناك مرة واحدة
            from .ui_scope import ViewAsBanner
            lay.addWidget(ViewAsBanner())
        self.progress.setVisible(False); self.bar.setVisible(False)           # الإحصائيات الثلاث القابلة للضغط تكفي (المرحلة 5)
        lay.addLayout(self.cards); lay.addWidget(self.progress); lay.addWidget(self.bar); lay.addWidget(self.panel_card)
        lay.addWidget(self.summary); lay.addWidget(self.scroll, 1)

    def _lists(self) -> None:
        def fill(combo, first, kind):
            combo.blockSignals(True); combo.clear(); combo.addItem(first, None)
            for o in sv.lookup_list(kind, False):
                combo.addItem(getattr(o, "label", o.name), o.id)
            combo.blockSignals(False)
        fill(self.branch, "كل الأفرع", "branch"); fill(self.department, "كل الأقسام", "department")
        fill(self.person, "كل الضباط", "person"); fill(self.position, "كل الأعمال الإضافية", "position")

    def filters(self) -> dict:
        d_from, d_to = self.range.values()
        return {"kind": self.kind.currentData() or "", "number": self.number.text().strip(), "text": self.text.text().strip(),
                "date_from": d_from, "date_to": d_to, "branch_id": self.branch.currentData(), "department_id": self.department.currentData(),
                "person_id": self.person.currentData(), "position_id": self.position.currentData(), "status": self.bar.value()}

    def show_record(self, kind: str, number: str) -> None:
        """يعرض سجلًا واحدًا (بنوعه ورقمه) بكل حالاته، للوصول من مركز المتابعة."""
        self.clear()
        for combo, value in ((self.kind, kind),):
            combo.blockSignals(True); combo.setCurrentIndex(max(combo.findData(value), 0)); combo.blockSignals(False)
        self.number.blockSignals(True); self.number.setText(str(number)); self.number.blockSignals(False)
        self.bar.set_value("active", emit=False)
        self._reset()

    def clear(self) -> None:
        for c in (self.kind, self.branch, self.department, self.person, self.position):
            c.blockSignals(True); c.setCurrentIndex(0); c.blockSignals(False)
        for e in (self.number, self.text):
            e.blockSignals(True); e.clear(); e.blockSignals(False)
        self.range.clear()
        self._reset()

    def _reset(self) -> None:
        self.limit = self.PAGE
        self.refresh()

    def _more(self) -> None:
        self.limit += self.PAGE
        self.refresh()

    def _stat(self, key: str, title: str, value, color: str, checked: bool) -> QPushButton:
        """إحصائية قابلة للضغط (تعرض عناصرها): متأخر / تم الاطلاع / الإجمالي — بلا أرقام مكررة أو معقدة."""
        b = QPushButton(f"{value}\n{title}"); b.setCheckable(True); b.setChecked(checked); b.setMinimumHeight(60)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(f"QPushButton {{ background: #ffffff; border: 1px solid #e2e8f0; border-bottom: 4px solid {color}; border-radius: 10px; "
                        f"font-size: 15px; font-weight: bold; color: {color}; }} QPushButton:checked {{ background: {color}; color: white; }}")
        b.clicked.connect(lambda _c=False, k=key: self.bar.set_value(k))
        return b

    @staticmethod
    def _indicator(title: str, value, color: str) -> QFrame:
        box = make_card(); lay = QVBoxLayout(box); lay.setContentsMargins(10, 8, 10, 8); lay.setSpacing(0)
        n = QLabel(str(value)); n.setAlignment(Qt.AlignmentFlag.AlignCenter); n.setStyleSheet(f"font-size: 26px; font-weight: bold; color: {color}; background: transparent;")
        t = QLabel(title); t.setAlignment(Qt.AlignmentFlag.AlignCenter); t.setStyleSheet("color: #475569; background: transparent;")
        lay.addWidget(n); lay.addWidget(t)
        return box

    def _clear(self) -> None:
        for lay in (self.body, self.cards):
            while lay.count():
                w = lay.takeAt(0).widget()
                if w:
                    w.hide(); w.setParent(None); w.deleteLater()       # يُفصل فورًا (لا ينتظر الحذف المؤجل) فلا تبقى بطاقات قديمة ظاهرة أو قابلة للإيجاد

    @safe
    def refresh(self) -> None:
        data = distribution.electronic_page(self.filters(), honor_view_as=True)           # «عرض حساب شخص» للمدير يسري هنا (رؤية فقط)
        sm, groups, counts = data["summary"], data["groups"], data["counts"]
        keep = {c.key for c in self.findChildren(DistributionGroupCard) if c.toggle.isChecked()}       # يبقى المفتوح مفتوحًا بعد التحديث
        pos = self.scroll.verticalScrollBar().value()
        self._clear()
        self.bar.set_counts({k: counts[k] for k in self.bar.buttons})
        current = self.bar.value()
        for key, title, color in (("pending", "متأخر (لم يتم الاطلاع)", LATE_RED), ("confirmed", "تم الاطلاع", status_style.GREEN), ("active", "إجمالي التوزيعات", "#1e40af")):
            self.cards.addWidget(self._stat(key, title, counts.get(key, 0), color, current == key), 1)
        self.summary.setText(f"{len(groups)} سجل معروض — تبدأ متابعة كل مستلم من وقت إضافته ولا مهلة للتأكيد" if groups else "")
        if not groups:
            empty = QLabel("لا توجد توزيعات إلكترونية بهذا الاختيار."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty); self.body.addStretch(1)
            return
        for g in groups[:self.limit]:
            self.body.addWidget(DistributionGroupCard(g, expanded=(g["kind"], g["record_id"]) in keep, on_change=self.refresh,
                                                      view_as=bool(data.get("view_as"))))
        if len(groups) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(groups) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)
        QTimer.singleShot(0, self, lambda: self.scroll.verticalScrollBar().setValue(pos))

    @safe
    def export(self) -> None:
        status = self.bar.value()
        info(self, f"تم التصدير بنجاح\n{distribution.export_follow_up(status if status in dist_rules.FOLLOW_STATUSES else 'all', honor_view_as=True)}")
