"""صفحة «طلعات الإبحار»: جدول الطلعات مع البحث والفلاتر، ونموذج الإضافة/التعديل، وتفاصيل الطلعة.
الحالة تُحسب تلقائيًا في app/voyages.py (لا تُختار يدويًا)."""
from __future__ import annotations

from datetime import datetime
import math

from PySide6.QtCore import QDate, QPointF, QRectF, QTime, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit, QProgressBar, QScrollArea,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTimeEdit, QVBoxLayout, QWidget, QFileDialog,
                               QGridLayout)

from . import clock, crew_report, security, services as sv, textutil, voyages as vo
from .ui import (REFRESH_TIP, DateRangeFilter, FilterBar, LookupPicker, SegmentBar, SelectRecordDialog, ask, fmt, fmt_dt, info, make_button,
                 make_date_edit, open_record_attachments, page_title, safe)

# لون النص ولون الخلفية لكل حالة
STATE_COLORS = {vo.UPCOMING: ("#1d4ed8", "#dbeafe"), vo.ONGOING: ("#0f766e", "#ccfbf1"),
                vo.NEEDS_COMPLETION: ("#c62828", "#fee2e2"), vo.COMPLETED: ("#15803d", "#dcfce7")}
STATE_ORDER = {vo.UPCOMING: 0, vo.ONGOING: 1, vo.NEEDS_COMPLETION: 2, vo.COMPLETED: 3}
COLUMNS = ["اسم الطلعة", "البند", "موضوع الطلعة", "تاريخ البداية", "تاريخ النهاية", "ساعات الإبحار", "الأميال البحرية", "الحالة"]
DEFAULT_WIDTHS = [200, 120, 280, 140, 140, 110, 120, 120]
TIME_FORMAT = "HH:mm"


def num_text(value: float | None) -> str:
    """رقم للعرض: «—» لو لم يُدخَل، والصفر يظهر صفرًا (مُدخَل)."""
    return "—" if value is None else f"{value:g}"


def _qdate(d: datetime) -> QDate:
    return QDate(d.year, d.month, d.day)


class VoyageDialog(QDialog):
    """إضافة / تعديل طلعة. التواريخ والأوقات قابلة للتعديل دائمًا (حتى بعد الاكتمال) وتُعاد الحالة تلقائيًا."""

    def __init__(self, parent, voyage_id: int | None = None):
        super().__init__(parent)
        self.voyage_id = voyage_id
        self.saved_id: int | None = None
        self.setWindowTitle("تعديل طلعة" if voyage_id else "إضافة طلعة")
        self.resize(620, 640)
        self.name = QLineEdit(); self.name.setMinimumHeight(34)
        self.category = LookupPicker("voyage_category", "البند")
        self.item_number = QLineEdit(); self.item_number.setMinimumHeight(34); self.item_number.setMaxLength(60)
        self.item_number.setPlaceholderText("اختياري: رقم البند الخاص بهذه الطلعة")
        self.topic = QPlainTextEdit(); self.topic.setFixedHeight(70)
        self.start_date, self.end_date = make_date_edit(), make_date_edit()
        self.start_time, self.end_time = QTimeEdit(QTime(8, 0)), QTimeEdit(QTime(16, 0))
        for t in (self.start_time, self.end_time):
            t.setDisplayFormat(TIME_FORMAT)
        self.start_date.dateChanged.connect(lambda d: self.end_date.setDate(d) if self.end_date.date() < d else None)
        self.hours, self.miles = QLineEdit(), QLineEdit()
        for e in (self.hours, self.miles):
            e.setPlaceholderText("اتركه فارغًا إن لم يُدخَل بعد"); e.setMinimumHeight(34)
        self.notes = QPlainTextEdit(); self.notes.setFixedHeight(60)
        self.member_ids: list[int] | None = None          # None = لم يُفتح اختيار الطاقم (لا يُمس كشف المشاركين عند الحفظ)
        self.crew_label = QLabel("لم يُحدَّد الطاقم بعد" if not voyage_id else "—"); self.crew_label.setWordWrap(True)
        self.crew_btn = make_button("اختيار الطاقم من «طاقم السفينة»", self.pick_crew, "gray")
        crew_box = QWidget(); crow = QHBoxLayout(crew_box); crow.setContentsMargins(0, 0, 0, 0)
        crow.addWidget(self.crew_label, 1); crow.addWidget(self.crew_btn)

        def pair(date_edit, time_edit) -> QWidget:
            box = QWidget(); row = QHBoxLayout(box); row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(date_edit, 1); row.addWidget(QLabel("الوقت")); row.addWidget(time_edit)
            return box

        form = QFormLayout()
        for label, widget in (("اسم الطلعة *", self.name), ("البند *", self.category), ("رقم البند", self.item_number), ("موضوع الطلعة *", self.topic),
                              ("تاريخ البداية *", pair(self.start_date, self.start_time)),
                              ("تاريخ النهاية *", pair(self.end_date, self.end_time)),
                              ("ساعات الإبحار", self.hours), ("الأميال البحرية", self.miles), ("طاقم السفينة", crew_box),
                              ("ملاحظات", self.notes)):
            lab = QLabel(label); lab.setObjectName("fieldLabel"); form.addRow(lab, widget)
        row = QHBoxLayout()
        btn_save = make_button("حفظ", self.save, "success"); btn_save.setDefault(True)
        row.addWidget(btn_save)
        row.addWidget(make_button("إلغاء", self.reject, "gray"))
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(page_title("تعديل طلعة" if voyage_id else "طلعة جديدة"))
        layout.addWidget(QLabel("الحالة تُحسب تلقائيًا من التواريخ ومتطلبات الاستكمال، ولا تُختار يدويًا."))
        layout.addLayout(form)
        layout.addLayout(row)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save)
        if voyage_id:
            self._load(vo.get_voyage(voyage_id))

    def _load(self, v: dict) -> None:
        self.name.setText(v["name"]); self.topic.setPlainText(v["topic"]); self.notes.setPlainText(v["notes"])
        self.category.set_value(v["category_id"], v["category"]); self.item_number.setText(v.get("item_number", ""))
        self.start_date.setDate(_qdate(v["start_at"])); self.end_date.setDate(_qdate(v["end_at"]))
        self.start_time.setTime(QTime(v["start_at"].hour, v["start_at"].minute))
        self.end_time.setTime(QTime(v["end_at"].hour, v["end_at"].minute))
        self.hours.setText("" if v["sea_hours"] is None else f"{v['sea_hours']:g}")
        self.miles.setText("" if v["nautical_miles"] is None else f"{v['nautical_miles']:g}")
        self.crew_label.setText(vo.crew_text(v["crew"]))

    @safe
    def pick_crew(self) -> None:
        dlg = VoyageMembersDialog(self, self.voyage_id, self.member_ids)
        if dlg.exec():
            self.member_ids = dlg.ids()
            self.crew_label.setText("المحدد: " + vo.crew_text(vo.crew_counts(
                [{"crew_category": p.crew_category} for p in sv.lookup_list("person", active_only=False, pool="all") if p.id in set(self.member_ids)])))

    @staticmethod
    def _combine(date_edit, time_edit) -> datetime:
        return datetime.combine(date_edit.date().toPython(), time_edit.time().toPython())

    @safe
    def save(self) -> None:
        data = {"name": self.name.text(), "category_id": self.category.value(), "item_number": self.item_number.text(), "topic": self.topic.toPlainText(),
                "start_at": self._combine(self.start_date, self.start_time), "end_at": self._combine(self.end_date, self.end_time),
                "sea_hours": self.hours.text(), "nautical_miles": self.miles.text(), "notes": self.notes.toPlainText(),
                "member_ids": self.member_ids}
        hours, miles = vo._number(data["sea_hours"], "ساعات الإبحار"), vo._number(data["nautical_miles"], "الأميال البحرية")
        warns = vo.data_warnings(data["start_at"], data["end_at"], hours, miles)
        if warns and not ask(self, "تنبيه على القيم المُدخَلة:\n• " + "\n• ".join(warns) + "\n\nهل تريد الحفظ رغم ذلك؟"):
            return
        self.saved_id = vo.save_voyage(data, self.voyage_id)
        self.accept()


class CrewLinkDialog(QDialog):
    """إضافة/تغيير رابط كشف الطاقم (Word أو PDF خارجي). يُخزَّن المسار فقط ولا يُنسخ الملف ولا يُعدَّل."""

    def __init__(self, parent, voyage_id: int, current: str = ""):
        super().__init__(parent)
        self.voyage_id = voyage_id
        self.setWindowTitle("تغيير رابط كشف الطاقم" if current else "إضافة كشف الطاقم"); self.resize(560, 190)
        self.link = QLineEdit(current); self.link.setMinimumHeight(34)
        self.link.setPlaceholderText(r"\\server\share\كشف_الطاقم.pdf   أو   Z:\الطلعات\كشف.docx   أو   https://...")
        browse = make_button("استعراض...", self.browse, "gray")
        row = QHBoxLayout(); row.addWidget(self.link, 1); row.addWidget(browse)
        buttons = QHBoxLayout(); buttons.addWidget(make_button("حفظ", self.save, "success"))
        buttons.addWidget(make_button("إلغاء", self.reject, "gray")); buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("اكتب مسار أو رابط ملف كشف الطاقم (يبقى الملف في مكانه ولا يُنسخ إلى البرنامج)."))
        layout.addLayout(row); layout.addLayout(buttons)

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "اختر ملف كشف الطاقم", "", "كشف الطاقم (*.pdf *.doc *.docx);;كل الملفات (*.*)")
        if path:
            self.link.setText(path)

    @safe
    def save(self) -> None:
        vo.set_crew_list(self.voyage_id, self.link.text())
        self.accept()


class SeaDataDialog(QDialog):
    """تسجيل / تعديل ساعات الإبحار والأميال الفعلية بعد انتهاء الطلعة (نافذة صغيرة بدل نموذج الطلعة كاملًا)."""

    def __init__(self, parent, voyage_id: int):
        super().__init__(parent)
        self.voyage_id = voyage_id
        v = vo.get_voyage(voyage_id)
        self.v = v
        self.setWindowTitle("تسجيل ساعات الإبحار والأميال"); self.resize(480, 230)
        self.hours = QLineEdit("" if v["sea_hours"] is None else f"{v['sea_hours']:g}")
        self.miles = QLineEdit("" if v["nautical_miles"] is None else f"{v['nautical_miles']:g}")
        for e in (self.hours, self.miles):
            e.setPlaceholderText("اتركه فارغًا إن لم يُدخَل بعد"); e.setMinimumHeight(34)
        form = QFormLayout()
        for label, w in (("ساعات الإبحار الفعلية", self.hours), ("الأميال البحرية الفعلية", self.miles)):
            lab = QLabel(label); lab.setObjectName("fieldLabel"); form.addRow(lab, w)
        row = QHBoxLayout()
        row.addWidget(make_button("حفظ", self.save, "success")); row.addWidget(make_button("إلغاء", self.reject, "gray")); row.addStretch()
        layout = QVBoxLayout(self)
        head = QLabel(f"⚓ {v['name']}   ({fmt_dt(v['start_at'])} ← {fmt_dt(v['end_at'])})"); head.setWordWrap(True)
        head.setStyleSheet("font-weight: bold;")
        layout.addWidget(head); layout.addLayout(form)
        layout.addWidget(QLabel("الصفر يُعدّ قيمة مُدخَلة، والفراغ يعني أنها لم تُدخَل بعد. يمكن تعديلها لاحقًا."))
        layout.addLayout(row)

    @safe
    def save(self) -> None:
        h, m = vo._number(self.hours.text(), "ساعات الإبحار"), vo._number(self.miles.text(), "الأميال البحرية")
        warns = vo.data_warnings(self.v["start_at"], self.v["end_at"], h, m)
        if warns and not ask(self, "تنبيه على القيم المُدخَلة:\n• " + "\n• ".join(warns) + "\n\nهل تريد الحفظ رغم ذلك؟"):
            return
        vo.set_sea_data(self.voyage_id, self.hours.text(), self.miles.text())
        self.accept()


# ---------------------------------------------------------------- إجراءات مشتركة بين البطاقة والتفاصيل
@safe
def act_set_sea_data(parent, voyage_id: int) -> bool:
    return bool(SeaDataDialog(parent, voyage_id).exec())



@safe
def act_assign_report(parent, voyage_id: int) -> bool:
    """إضافة تقرير النجاح: اختيار مكاتبة صادرة موجودة (تعيين صريح؛ مجرد الربط لا يجعلها تقرير نجاح)."""
    dlg = SelectRecordDialog(parent, "correspondence", "صادر")
    if not dlg.exec():
        return False
    if len(dlg.selected_ids) != 1:
        info(parent, "اختر مكاتبة صادرة واحدة فقط لتكون تقرير النجاح.")
        return False
    vo.set_success_report(voyage_id, dlg.selected_ids[0])
    return True


@safe
def act_open_report(parent, voyage_id: int) -> None:
    report = vo.get_voyage_links(voyage_id)["report"]
    if report:
        open_record_attachments(parent, report["record_id"], "correspondence", include_related=False)


@safe
def act_remove_report(parent, voyage_id: int) -> bool:
    if ask(parent, "إزالة تعيين تقرير النجاح؟\nالمكاتبة نفسها لا تُحذف، وستعود الطلعة إلى «تحتاج استكمال» إن كانت منتهية."):
        vo.clear_success_report(voyage_id)
        return True
    return False


class VoyageMembersDialog(QDialog):
    """اختيار طاقم الطلعة من قائمة «طاقم السفينة أثناء طلعات الإبحار» (ومن شارك سابقًا يبقى ظاهرًا): تحديد الكل / إلغاء تحديد الكل (للظاهر بعد البحث والتصفية)،
    وتحديد أو إلغاء كل شخص منفردًا، وبحث بالاسم أو الرتبة أو الفرع. إلغاء الاختيار يزيل الفرد من كشف هذه الطلعة فقط ولا يحذفه.
    voyage_id=None (طلعة جديدة) أو selected لتحديد مسبق بدل قراءة الطلعة."""
    def __init__(self, parent, voyage_id: int | None = None, selected=None):
        super().__init__(parent)
        self.setWindowTitle("طاقم الطلعة — اختيار المشاركين"); self.setMinimumSize(520, 440); self.resize(600, 580)
        if selected is not None:
            current = set(selected)
        else:
            current = {m["person_id"] for m in vo.get_members(voyage_id)} if voyage_id else set()
        branches = {b.id: b.name for b in sv.lookup_list("branch", False)}
        self.search = QLineEdit(); self.search.setPlaceholderText("ابحث بالاسم أو الرتبة أو الفرع..."); self.search.setMinimumHeight(34)
        self.category = QComboBox(); self.category.addItem("كل التصنيفات", "")
        for key, label in textutil.CREW_CATEGORIES.items():
            self.category.addItem(label, key)
        self.list = QListWidget()
        self._items: list[tuple] = []                     # (item, نص البحث، التصنيف)
        people = {p.id: p for p in sv.lookup_list("voyage_crew", active_only=False)}
        for p in sv.lookup_list("person", active_only=False, pool="all"):          # من شارك سابقًا يبقى ظاهرًا حتى لو خرج من القائمة
            if p.id in current:
                people.setdefault(p.id, p)
        order = {b.id: n for n, b in enumerate(sv.lookup_list("branch", False))}              # ترتيب القيادة/الأفرع كما حدده المدير
        self._headers: list[tuple] = []                                                       # (عنوان الفرع، عناصره)
        last, members = object(), []
        ordered = sorted(people.values(), key=lambda p: (order.get(p.branch_id, 10 ** 6), list(textutil.CREW_CATEGORIES).index(p.crew_category or "other"),
                                                         textutil.nat_key(p.name)))
        for p in ordered:
            if not p.is_active and p.id not in current:       # المعطّل يظهر فقط لو كان مشاركًا سابقًا
                continue
            if p.branch_id != last:
                header = QListWidgetItem(f"▪ {branches.get(p.branch_id, 'بدون فرع')}")
                header.setFlags(Qt.ItemFlag.ItemIsEnabled)                                    # عنوان مجموعة بسيط (لا يُحدَّد)
                f = header.font(); f.setBold(True); header.setFont(f)
                header.setBackground(QColor("#e2e8f0")); header.setForeground(QColor("#334155"))
                self.list.addItem(header)
                members = []; self._headers.append((header, members)); last = p.branch_id
            cat = p.crew_category or "other"
            extra = textutil.CREW_CATEGORIES[cat]
            text = p.label + ("" if p.is_active else " (معطّل)") + f"   [{extra}]"
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if p.id in current else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            self.list.addItem(item)
            members.append(item)
            self._items.append((item, textutil.normalize(text + " " + p.rank + " " + branches.get(p.branch_id, "")), cat))
        self.count = QLabel(); self.count.setObjectName("pageSub")
        self.search.textChanged.connect(self._filter)
        self.category.currentIndexChanged.connect(lambda _i: self._filter(self.search.text()))
        self.list.itemChanged.connect(lambda _i: self._update_count())
        self.btn_all = make_button("تحديد الكل", self.select_all, "gray")
        self.btn_none = make_button("إلغاء تحديد الكل", self.clear_all, "gray")
        tools = QHBoxLayout(); tools.addWidget(self.search, 1); tools.addWidget(self.category); tools.addWidget(self.btn_all); tools.addWidget(self.btn_none)
        row = QHBoxLayout()
        row.addWidget(make_button("اعتماد", self.accept, "success")); row.addWidget(make_button("إلغاء", self.reject, "gray")); row.addStretch()
        lay = QVBoxLayout(self)
        if not self._items:
            lay.addWidget(QLabel("لا يوجد أشخاص في «طاقم السفينة أثناء طلعات الإبحار». أضفهم من «إدارة القوائم ← طاقم السفينة أثناء طلعات الإبحار»."))
        lay.addLayout(tools); lay.addWidget(self.list, 1); lay.addWidget(self.count); lay.addLayout(row)
        self._update_count()

    def _filter(self, text: str) -> None:
        words, cat = textutil.normalize(text).split(), self.category.currentData()
        for item, blob, item_cat in self._items:
            item.setHidden(not (all(w in blob for w in words) and (not cat or item_cat == cat)))
        for header, members in self._headers:
            header.setHidden(all(m.isHidden() for m in members))

    def _set_visible(self, state) -> None:
        self.list.blockSignals(True)
        for item, _b, _c in self._items:
            if not item.isHidden():
                item.setCheckState(state)
        self.list.blockSignals(False)
        self._update_count()

    def select_all(self) -> None:
        self._set_visible(Qt.CheckState.Checked)

    def clear_all(self) -> None:
        self._set_visible(Qt.CheckState.Unchecked)

    def ids(self) -> list[int]:
        return [item.data(Qt.ItemDataRole.UserRole) for item, _b, _c in self._items if item.checkState() == Qt.CheckState.Checked]

    def _update_count(self) -> None:
        chosen = [c for item, _b, c in self._items if item.checkState() == Qt.CheckState.Checked]
        crew = vo.crew_counts([{"crew_category": c} for c in chosen])
        self.count.setText("المحدد: " + vo.crew_text(crew))


@safe
def act_edit_members(parent, voyage_id: int) -> bool:
    dlg = VoyageMembersDialog(parent, voyage_id)
    if not dlg.exec():
        return False
    res = vo.set_members(voyage_id, dlg.ids())
    return bool(res["added"] or res["removed"])


@safe
def act_set_crew(parent, voyage_id: int) -> bool:
    current = vo.get_voyage(voyage_id)["crew_list_link"]
    return bool(CrewLinkDialog(parent, voyage_id, current).exec())


@safe
def act_open_crew(parent, voyage_id: int) -> None:
    vo.open_crew_list(voyage_id)


@safe
def act_remove_crew(parent, voyage_id: int) -> bool:
    if ask(parent, "إزالة رابط كشف الطاقم؟\nملف الكشف نفسه لا يُحذف، وستعود الطلعة إلى «تحتاج استكمال» إن كانت منتهية."):
        vo.clear_crew_list(voyage_id)
        return True
    return False


@safe
def act_add_links(parent, voyage_id: int, kind: str, ctype: str) -> bool:
    already = [r["record_id"] for r in vo.get_voyage_links(voyage_id)[kind]]
    dlg = SelectRecordDialog(parent, kind, ctype, exclude_ids=already)
    if not dlg.exec():
        return False
    errors = []
    for rid in dlg.selected_ids:
        try:
            vo.link_record(voyage_id, kind, rid)
        except security.AppError as exc:
            errors.append(str(exc))
    if errors:
        info(parent, "\n".join(dict.fromkeys(errors)))
    return True


@safe
def act_open_link(parent, item: dict) -> None:
    open_record_attachments(parent, item["record_id"], item["kind"])


@safe
def act_remove_link(parent, voyage_id: int, item: dict) -> bool:
    if ask(parent, f"إزالة ربط {item['type']} رقم {item['number']} عن الطلعة؟\nالسجل نفسه لا يُحذف."):
        vo.unlink_record(voyage_id, item["kind"], item["record_id"])
        return True
    return False


def link_menu(parent, anchor, voyage_id: int, kind: str, after) -> None:
    """زر «إضافة مكاتبة / إشارة»: قائمة وارد/صادر ثم اختيار سجل موجود وربطه (ويُستدعى after لتحديث العرض)."""
    menu = QMenu(parent)
    for ctype in ("وارد", "صادر"):
        menu.addAction(f"{sv.KINDS[kind]['one']} {ctype}",
                       lambda t=ctype: after() if act_add_links(parent, voyage_id, kind, t) else None)
    menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))


class VoyageDetailsDialog(QDialog):
    """تفاصيل الطلعة: بياناتها، بيانات الإبحار الفعلية، ومتطلبات الاستكمال (الحالة تُعاد حسابها عند الفتح)."""

    def __init__(self, parent, voyage_id: int):
        super().__init__(parent)
        self.voyage_id = voyage_id
        self.setWindowTitle("تفاصيل الطلعة"); self.resize(640, 640)
        self.body = QVBoxLayout(); self.body.setSpacing(10)
        inner = QWidget(); inner.setLayout(self.body)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(inner)
        row = QHBoxLayout()
        self.btn_edit = make_button("✏ تعديل", self.edit, "gray"); self.btn_edit.setEnabled(security.can("edit"))
        row.addWidget(self.btn_edit); row.addStretch(); row.addWidget(make_button("إغلاق", self.accept, "gray"))
        layout = QVBoxLayout(self); layout.addWidget(scroll, 1); layout.addLayout(row)
        self.changed = False
        self._problems: dict[str, str] = {}              # نتيجة فحص وجود ملف الكشف (تُحفظ كي لا نفحص الشبكة مع كل تحديث)
        self.refresh()

    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()

    @staticmethod
    def _section(title: str) -> tuple[QLabel, QFrame, QFormLayout]:
        lab = QLabel(title); lab.setObjectName("sectionTitle")
        card = QFrame(); card.setStyleSheet("QFrame { background: white; border: 1px solid #e2e8f0; border-radius: 10px; }")
        form = QFormLayout(card); form.setContentsMargins(14, 10, 14, 10); form.setVerticalSpacing(8)
        return lab, card, form

    @staticmethod
    def _row(form: QFormLayout, label: str, value: str, color: str = "") -> None:
        key = QLabel(label); key.setStyleSheet("font-weight: bold; border: none; background: transparent;")
        val = QLabel(value); val.setWordWrap(True); val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        val.setStyleSheet(f"border: none; background: transparent; {('color: ' + color + '; font-weight: bold;') if color else ''}")
        form.addRow(key, val)

    @safe
    def refresh(self) -> None:
        v = vo.get_voyage(self.voyage_id)
        self._clear()
        fg, _bg = STATE_COLORS[v["state"]["key"]]
        lab, card, form = self._section("بيانات الطلعة")
        self._row(form, "اسم الطلعة", v["name"])
        self._row(form, "البند", v["category"] + ("" if v["category_active"] else "  (بند موقوف)"))
        if v.get("item_number"):
            self._row(form, "رقم البند", v["item_number"])
        self._row(form, "موضوع الطلعة", v["topic"])
        self._row(form, "تاريخ البداية", fmt_dt(v["start_at"])); self._row(form, "تاريخ النهاية", fmt_dt(v["end_at"]))
        self._row(form, "الحالة الحالية", v["state"]["label"], fg)
        for w in (lab, card):
            self.body.addWidget(w)
        lab, card, form = self._section("بيانات الإبحار الفعلية")
        self._row(form, "ساعات الإبحار", "لم تُدخَل" if v["sea_hours"] is None else num_text(v["sea_hours"]))
        self._row(form, "الأميال البحرية", "لم تُدخَل" if v["nautical_miles"] is None else num_text(v["nautical_miles"]))
        if v["notes"]:
            self._row(form, "ملاحظات", v["notes"])
        for warning in v["warnings"]:
            self._row(form, "⚠ تنبيه", warning, "#d97706")
        sea_btn = make_button("تسجيل ساعات الإبحار والأميال", self.set_sea, "gray"); sea_btn.setEnabled(security.can("edit"))
        form.addRow(sea_btn)
        for w in (lab, card):
            self.body.addWidget(w)
        links = vo.get_voyage_links(self.voyage_id)
        self._report_section(links["report"])
        self._crew_section(v["crew_list_link"])
        self._members_section(vo.get_members(self.voyage_id))
        self._links_section("المكاتبات المرتبطة", "correspondence", links["correspondence"])
        self._links_section("الإشارات المرتبطة", "signal", links["signal"])
        self._checklist(v)
        self.body.addStretch(1)

    @staticmethod
    def _holder(layout: QHBoxLayout) -> QWidget:
        w = QWidget(); w.setLayout(layout); w.setStyleSheet("border: none; background: transparent;")
        return w

    def _report_section(self, report: dict | None) -> None:
        lab, card, form = self._section("تقرير النجاح")
        can = security.can("edit")
        row = QHBoxLayout(); row.setSpacing(8)
        if report is None:
            text = QLabel("لم يُعيَّن تقرير نجاح بعد (يجب أن يكون مكاتبة صادرة)."); text.setStyleSheet("border: none; background: transparent; color: #c62828;")
            row.addWidget(text, 1)
            btn = make_button("إضافة تقرير النجاح", self.assign_report, "success"); btn.setEnabled(can); row.addWidget(btn)
        else:
            if report["valid"]:
                text = QLabel(f"مكاتبة صادرة رقم {report['number']}: {report['title']}  ({fmt(report['date'])})")
                text.setStyleSheet("border: none; background: transparent; color: #15803d; font-weight: bold;")
            else:
                text = QLabel(f"⚠ التقرير المعيَّن لم يعد صالحًا ({report['problem']}) ولا يُحتسب في الاستكمال. استبدله أو أزل التعيين.")
                text.setStyleSheet("border: none; background: transparent; color: #c62828; font-weight: bold;")
            text.setWordWrap(True)
            row.addWidget(text, 1)
            if report["valid"]:
                row.addWidget(make_button("📎 فتح", self.open_report, "gray"))
            for caption, slot in (("استبدال", self.assign_report), ("إزالة التعيين", self.remove_report)):
                btn = make_button(caption, slot, "gray"); btn.setEnabled(can); row.addWidget(btn)
        form.addRow(self._holder(row))
        for w in (lab, card):
            self.body.addWidget(w)

    def _crew_section(self, link: str) -> None:
        lab, card, form = self._section("كشف الطاقم")
        can = security.can("edit")
        row = QHBoxLayout(); row.setSpacing(8)
        if not link:
            text = QLabel("لم يُضَف كشف الطاقم بعد (ملف Word أو PDF خارجي)."); text.setStyleSheet("border: none; background: transparent; color: #c62828;")
            row.addWidget(text, 1)
            btn = make_button("إضافة كشف الطاقم", self.set_crew, "success"); btn.setEnabled(can); row.addWidget(btn)
            form.addRow(self._holder(row))
        else:
            if link not in self._problems:
                self._problems[link] = vo.crew_link_problem(link)
            problem = self._problems[link]
            text = QLabel(link); text.setWordWrap(True); text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.setStyleSheet("border: none; background: transparent; color: #15803d; font-weight: bold;")
            row.addWidget(text, 1)
            row.addWidget(make_button("📎 فتح الكشف", self.open_crew, "gray"))
            for caption, slot in (("تغيير الرابط", self.set_crew), ("إزالة الرابط", self.remove_crew)):
                btn = make_button(caption, slot, "gray"); btn.setEnabled(can); row.addWidget(btn)
            form.addRow(self._holder(row))
            if problem:
                warn = QLabel(f"⚠ {problem} الرابط محفوظ، لكن تأكد من المسار أو من الاتصال بالسيرفر.")
                warn.setWordWrap(True); warn.setStyleSheet("border: none; background: transparent; color: #d97706; font-weight: bold;")
                form.addRow(warn)
        for w in (lab, card):
            self.body.addWidget(w)

    def _members_section(self, members: list) -> None:
        lab, card, form = self._section(f"الأفراد المشاركون ({len(members)})")
        can = security.can("edit")
        if members:                                       # إحصائية الطاقم: ضباط / أفراد / درجات أخرى / الإجمالي
            form.addRow(QLabel("👥 " + vo.crew_text(vo.crew_counts(members))))
        row = QHBoxLayout(); row.setSpacing(8)
        row.addWidget(QLabel("لم يُحدَّد مشاركون بعد." if not members else "قائمة المشاركين في هذه الطلعة (تُحتسب ساعاتها لكل منهم كاملة)."), 1)
        btn = make_button("إدارة المشاركين", self.edit_members, "success" if not members else "gray"); btn.setEnabled(can); row.addWidget(btn)
        form.addRow(self._holder(row))
        for m in members:
            detail = " — ".join(x for x in (m["category_label"], m["branch"]) if x) or "—"
            self._row(form, m["label"] + ("" if m["is_active"] else " (معطّل)"), detail)
        for w in (lab, card):
            self.body.addWidget(w)

    @safe
    def edit_members(self) -> None:
        if act_edit_members(self, self.voyage_id):
            self.changed = True
            self.refresh()

    @safe
    def set_sea(self) -> None:
        if act_set_sea_data(self, self.voyage_id):
            self.changed = True
            self.refresh()

    @safe
    def set_crew(self) -> None:
        if act_set_crew(self, self.voyage_id):
            self._problems.clear()
            self.changed = True
            self.refresh()

    @safe
    def open_crew(self) -> None:
        act_open_crew(self, self.voyage_id)

    @safe
    def remove_crew(self) -> None:
        if act_remove_crew(self, self.voyage_id):
            self._problems.clear()
            self.changed = True
            self.refresh()

    def _links_section(self, title: str, kind: str, items: list[dict]) -> None:
        lab, card, form = self._section(f"{title} ({len(items)})")
        add = make_button("➕ إضافة مكاتبة" if kind == "correspondence" else "➕ إضافة إشارة", lambda _c=False, k=kind: self._add_menu(k), "gray"); add.setEnabled(security.can("edit"))
        self._add_btns = getattr(self, "_add_btns", {}); self._add_btns[kind] = add
        form.addRow(self._holder(self._row_of(add)))
        if not items:
            empty = QLabel("لا توجد سجلات مرتبطة."); empty.setStyleSheet("border: none; background: transparent; color: #64748b;")
            form.addRow(empty)
        for it in items:
            row = QHBoxLayout(); row.setSpacing(8)
            text = QLabel(f"{it['type']} رقم {it['number']}: {it['title']}  ({fmt(it['date'])})"); text.setWordWrap(True)
            text.setStyleSheet("border: none; background: transparent;")
            row.addWidget(text, 1)
            row.addWidget(make_button("📎 فتح المرفق", lambda _c=False, i=it: self.open_link(i), "gray"))
            rm = make_button("✖ إزالة الربط", lambda _c=False, i=it: self.remove_link(i), "gray"); rm.setEnabled(security.can("edit"))
            row.addWidget(rm)
            form.addRow(self._holder(row))
        for w in (lab, card):
            self.body.addWidget(w)

    @staticmethod
    def _row_of(widget) -> QHBoxLayout:
        row = QHBoxLayout(); row.addWidget(widget); row.addStretch()
        return row

    def _add_menu(self, kind: str) -> None:
        def after():
            self.changed = True
            self.refresh()
        link_menu(self, self._add_btns[kind], self.voyage_id, kind, after)


    @safe
    def open_link(self, item: dict) -> None:
        act_open_link(self, item)

    @safe
    def remove_link(self, item: dict) -> None:
        if act_remove_link(self, self.voyage_id, item):
            self.changed = True
            self.refresh()

    @safe
    def assign_report(self) -> None:
        if act_assign_report(self, self.voyage_id):
            self.changed = True
            self.refresh()

    @safe
    def open_report(self) -> None:
        act_open_report(self, self.voyage_id)

    @safe
    def remove_report(self) -> None:
        if act_remove_report(self, self.voyage_id):
            self.changed = True
            self.refresh()

    def _checklist(self, v: dict) -> None:
        lab, card, form = self._section("متطلبات استكمال الطلعة")
        comp = v["completion"]
        top = QLabel(f"{comp['done']} / {comp['total']} — {comp['percent']}%")
        top.setStyleSheet("font-size: 16px; font-weight: bold; border: none; background: transparent;")
        bar = QProgressBar(); bar.setRange(0, 100); bar.setValue(comp["percent"]); bar.setTextVisible(False); bar.setFixedHeight(10)
        form.addRow(top); form.addRow(bar)
        for key, label in vo.REQUIREMENTS:
            ok = v["requirements"][key]
            text = QLabel(("✔  " if ok else "✖  ") + label + ("" if ok else "  — ناقص"))
            text.setStyleSheet(f"border: none; background: transparent; color: {'#15803d' if ok else '#c62828'}; font-weight: bold;")
            row = QHBoxLayout(); row.addWidget(text, 1)
            if not ok and key in ("sea_hours", "nautical_miles") and security.can("edit"):
                row.addWidget(make_button("تسجيل ساعات الإبحار والأميال", self.set_sea, "gray"))
            if not ok and key == "success_report" and security.can("edit"):
                row.addWidget(make_button("إضافة تقرير النجاح", self.assign_report, "gray"))
            if not ok and key == "crew_list" and security.can("edit"):
                row.addWidget(make_button("إضافة", self.set_crew, "gray"))
            holder = QWidget(); holder.setLayout(row)
            holder.setStyleSheet("border: none; background: transparent;")
            form.addRow(holder)
        for w in (lab, card):
            self.body.addWidget(w)

    @safe
    def edit(self) -> None:
        if VoyageDialog(self, self.voyage_id).exec():
            self.changed = True
            self.refresh()


class VoyageLinksBox(QWidget):
    """حقل «هذا السجل يخص طلعة إبحار» في نموذج المكاتبة/الإشارة: ربط بطلعة أو أكثر من الطلعات الموجودة.
    الربط يُنفَّذ بعد حفظ السجل (apply). إلغاء التحديد يفك ارتباط السجل بكل الطلعات. مستقل تمامًا عن ربط الزيارات."""

    def __init__(self, cid: int | None, kind: str):
        super().__init__()
        self.cid, self.kind = cid, kind
        self.links: list[int] = []
        self.existing: set[int] = set()
        self.labels: dict[int, str] = {}
        self.check = QCheckBox("هذا السجل يخص طلعة إبحار")
        self.panel = QWidget()
        self.combo = QComboBox(); self.combo.setMinimumHeight(34)
        self.btn_add = make_button("إضافة للقائمة", lambda _c=False: self._add(), "gray")
        self.list = QListWidget(); self.list.setFixedHeight(80)
        self.btn_remove = make_button("إزالة المحدد", self._remove, "gray")
        self.btn_new = make_button("+ إضافة طلعة إبحار جديدة", self._new, "success")
        self.btn_new.setEnabled(security.can("create"))
        row1 = QHBoxLayout(); row1.addWidget(self.combo, 1); row1.addWidget(self.btn_add); row1.addWidget(self.btn_remove)
        row0 = QHBoxLayout(); row0.addWidget(self.btn_new); row0.addStretch()
        pl = QVBoxLayout(self.panel); pl.setContentsMargins(0, 0, 0, 0); pl.addLayout(row1); pl.addLayout(row0); pl.addWidget(self.list)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(self.check); lay.addWidget(self.panel)
        self.check.toggled.connect(self.panel.setVisible)
        self._reload()
        if cid:
            for x in vo.voyages_of_record(kind, cid):
                self.existing.add(x["voyage_id"])
                self.labels.setdefault(x["voyage_id"], f"{x['name']} ({fmt_dt(x['start_at'])})")
            self.links = sorted(self.existing)
        self.check.setChecked(bool(self.links))
        self.panel.setVisible(self.check.isChecked())
        self._show()

    def _reload(self, select: int | None = None) -> None:
        """يعيد تحميل قائمة الطلعات (بعد إنشاء طلعة جديدة مثلًا) دون المساس بباقي بيانات نموذج المكاتبة."""
        self.combo.clear()
        self.combo.addItem("— اختر طلعة —", None)
        for v in vo.voyage_choices():
            self.labels[v["id"]] = f"{v['name']} ({fmt_dt(v['start_at'])})"
            self.combo.addItem(self.labels[v["id"]], v["id"])
        if select:
            self.combo.setCurrentIndex(self.combo.findData(select))

    @safe
    def _new(self) -> None:
        """إنشاء طلعة جديدة من داخل نموذج المكاتبة/الإشارة (نافذة فوقه، فلا تضيع بياناته) ثم إضافتها للربط تلقائيًا."""
        dlg = VoyageDialog(self.window())
        if dlg.exec() and dlg.saved_id:
            self._reload(dlg.saved_id)
            self._add(dlg.saved_id)

    def _show(self) -> None:
        self.list.clear()
        for vid in self.links:
            item = QListWidgetItem(f"⚓ {self.labels.get(vid, vid)}"); item.setData(Qt.ItemDataRole.UserRole, vid)
            self.list.addItem(item)

    def _add(self, vid: int | None = None) -> None:
        if vid is None:
            vid = self.combo.currentData()
        if not vid:
            info(self, "اختر طلعة من القائمة أو أنشئ طلعة جديدة.")
            return
        if vid in self.links:
            info(self, "هذه الطلعة مضافة بالفعل.")
            return
        self.links.append(vid)
        self.check.setChecked(True)
        self._show()

    def _remove(self) -> None:
        item = self.list.currentItem()
        if item is None:
            info(self, "اختر طلعة من القائمة أولًا.")
            return
        self.links.remove(item.data(Qt.ItemDataRole.UserRole))
        self._show()

    def value(self) -> list[int]:
        return list(self.links) if self.check.isChecked() else []

    def apply(self, record_id: int) -> list[str]:
        """بعد حفظ السجل: يربط الجديد ويفك المحذوف. يرجع رسائل أي ربط تعذّر (السجل نفسه يكون قد حُفظ)."""
        wanted, errors = set(self.value()), []
        for vid in sorted(self.existing - wanted):
            try:
                vo.unlink_record(vid, self.kind, record_id)
                self.existing.discard(vid)
            except security.AppError as exc:
                errors.append(str(exc))
        for vid in sorted(wanted - self.existing):
            try:
                vo.link_record(vid, self.kind, record_id)
                self.existing.add(vid)
            except security.AppError as exc:
                errors.append(str(exc))
        return errors


def voyages_table(rows: list[dict], with_members: bool = False) -> QTableWidget:
    """جدول طلعات (للإحصاءات): الصف يحمل رقم الطلعة في عموده الأول (UserRole) لفتح التفاصيل بالضغط المزدوج.
    الساعات والأميال غير المسجلة تظهر «غير مسجل» ولا تُعرض صفرًا."""
    headers = ["الطلعة", "البند", "البداية", "النهاية", "ساعات الإبحار", "الأميال البحرية"] + (["المشاركون"] if with_members else []) + ["الحالة"]
    table = QTableWidget(len(rows), len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(32)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    for i, r in enumerate(rows):
        cells = [r["name"], r["category"] + (f" — رقم {r['item_number']}" if r.get("item_number") else ""), fmt_dt(r["start_at"]), fmt_dt(r["end_at"]),
                 "غير مسجل" if r["sea_hours"] is None else num_text(r["sea_hours"]),
                 "غير مسجل" if r["nautical_miles"] is None else num_text(r["nautical_miles"])]
        if with_members:
            cells.append(str(r.get("members", 0)))
        cells.append(r["state_label"])
        for j, text in enumerate(cells):
            item = QTableWidgetItem(text)
            if j == 0:
                item.setData(Qt.ItemDataRole.UserRole, r["id"] if "id" in r else r["voyage_id"])
            if text == "غير مسجل":
                item.setForeground(QColor("#c62828"))
            table.setItem(i, j, item)
    table.setMinimumHeight(min(380, 44 + 32 * max(len(rows), 1)))
    return table


def _open_voyage_from(table: QTableWidget, item, parent, after) -> None:
    first = table.item(item.row(), 0)
    if first is not None and first.data(Qt.ItemDataRole.UserRole):
        VoyageDetailsDialog(parent, first.data(Qt.ItemDataRole.UserRole)).exec()
        after()


def counter_text(value: float | int) -> str:
    """نص عدّاد: فواصل آلاف وكسر عشري مختصر (1,234.5)، لا صيغة علمية للأرقام الكبيرة."""
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _parse_num(text: str) -> float:
    try:
        return max(0.0, float(str(text).replace(",", "").strip()))
    except (ValueError, TypeError):
        return 0.0


def _nice_ceiling(value: float, unit: str) -> float:
    """سقف تدريجي أنيق لمقياس العداد (مثل 10، 50، 100، 500، 1000...) بحيث يظهر السهم بوضوح مهما كانت القيمة."""
    base = 100.0 if "ساعة" in unit else (500.0 if "ميل" in unit else 20.0)
    if value <= 0:
        return base
    cap = base
    while cap < value * 1.15:
        for mult in (2.0, 2.5, 2.0):
            cap *= mult
            if cap >= value * 1.15:
                break
    return cap


class _GaugeDial(QWidget):
    """مقياس دائري على شكل عداد السيارة (قوس 240° + تدريجات + سهم مؤشر + قراءة رقمية واضحة) بألوان فاتحة متناسقة مع الشاشة."""

    def __init__(self, value_text: str, unit: str, color: str):
        super().__init__()
        self._value_text = value_text
        self._value = _parse_num(value_text)
        self._unit = unit
        self._color = QColor(color)
        self._max = _nice_ceiling(self._value, unit)
        self.setMinimumSize(170, 140)
        self.setFixedHeight(144)

    def paintEvent(self, _event) -> None:       # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        size = min(w - 20, h - 10)
        cx, cy = w / 2.0, h * 0.62
        radius = size * 0.48
        arc_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

        # زاوية البداية 210° (أسفل اليسار) وتمتد 240° مع عقارب الساعة حتى -30° (أسفل اليمين)
        start_deg = 210.0
        span_deg = 240.0
        ratio = min(1.0, self._value / self._max) if self._max > 0 else 0.0

        # خلفية القوس الفاتحة
        track_pen = QPen(QColor("#e2e8f0"), 11.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawArc(arc_rect, int(start_deg * 16), int(-span_deg * 16))

        # القوس الملوّن حسب القيمة الفعلية
        if ratio > 0.002:
            val_pen = QPen(self._color, 11.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(val_pen)
            p.drawArc(arc_rect, int(start_deg * 16), int(-span_deg * ratio * 16))

        # شرطات التدريج حول القوس
        steps = 20
        for i in range(steps + 1):
            ang = math.radians(start_deg - (span_deg * i / steps))
            major = (i % 5 == 0)
            r_out = radius - 9.0
            r_in = r_out - (8.0 if major else 4.5)
            p.setPen(QPen(QColor("#64748b" if major else "#cbd5e1"), 1.8 if major else 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx + r_in * math.cos(ang), cy - r_in * math.sin(ang)),
                       QPointF(cx + r_out * math.cos(ang), cy - r_out * math.sin(ang)))

        # علامتا البداية (0) والنهاية (الحد الأقصى للمقياس)
        scale_font = QFont(self.font())
        scale_font.setPointSize(8)
        p.setFont(scale_font)
        p.setPen(QColor("#94a3b8"))
        for label, frac in (("0", 0.0), (counter_text(self._max), 1.0)):
            ang = math.radians(start_deg - span_deg * frac)
            lx = cx + (radius - 23.0) * math.cos(ang)
            ly = cy - (radius - 23.0) * math.sin(ang)
            p.drawText(QRectF(lx - 24, ly - 9, 48, 18), Qt.AlignmentFlag.AlignCenter, label)

        # سهم المؤشر (مثل عداد السيارة)
        needle_ang = math.radians(start_deg - span_deg * ratio)
        tip_r = radius - 14.0
        base_r = 9.0
        half_w = 3.2
        perp = needle_ang + math.pi / 2.0
        tip = QPointF(cx + tip_r * math.cos(needle_ang), cy - tip_r * math.sin(needle_ang))
        tail = QPointF(cx - base_r * math.cos(needle_ang), cy + base_r * math.sin(needle_ang))
        left = QPointF(cx + half_w * math.cos(perp), cy - half_w * math.sin(perp))
        right = QPointF(cx - half_w * math.cos(perp), cy + half_w * math.sin(perp))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#14284b")))
        p.drawPolygon(QPolygonF([tip, left, tail, right]))

        # محور السهم المركزي
        p.setBrush(QBrush(QColor("#14284b")))
        p.drawEllipse(QPointF(cx, cy), 6.5, 6.5)
        p.setBrush(QBrush(self._color))
        p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

        # القراءة الرقمية الدقيقة + الوحدة أسفل المحور
        val_font = QFont(self.font())
        val_font.setPixelSize(20)
        val_font.setBold(True)
        p.setFont(val_font)
        p.setPen(QColor("#0f172a"))
        p.drawText(QRectF(cx - 75, cy + 12, 150, 26), Qt.AlignmentFlag.AlignCenter, self._value_text)
        if self._unit:
            unit_font = QFont(self.font())
            unit_font.setPixelSize(11)
            unit_font.setBold(True)
            p.setFont(unit_font)
            p.setPen(self._color)
            p.drawText(QRectF(cx - 75, cy + 36, 150, 18), Qt.AlignmentFlag.AlignCenter, self._unit)


class OdometerCard(QFrame):
    """عدّاد إحصائي بشكل عدّاد السيارة (مقياس دائري بسهم وقراءة رقمية) بألوان فاتحة متناسقة مع واجهة البرنامج."""

    def __init__(self, key: str, title: str, value: str, unit: str, color: str):
        super().__init__()
        self.key, self.value_text = key, value
        self.setObjectName("odometer")
        self.setStyleSheet(
            f"QFrame#odometer {{ background: #ffffff; border: 1px solid #e2e8f0; border-top: 4px solid {color}; border-radius: 14px; }}"
        )
        self.setToolTip(f"{title}: {value} {unit}".strip())
        self.dial = _GaugeDial(value, unit, color)
        name = QLabel(title); name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.setStyleSheet("color: #1e293b; font-size: 13px; font-weight: bold; background: transparent; border: none;")
        lay = QVBoxLayout(self); lay.setContentsMargins(10, 8, 10, 10); lay.setSpacing(2)
        lay.addWidget(self.dial); lay.addWidget(name)


class VoyageStatsPanel(QWidget):
    """إحصائيات السفينة: عدّادات (ساعات/أميال/عدد الطلعات) للنتائج المفلترة في أعلى الصفحة فقط (لا فترة ثانية هنا)، ثم التوزيع حسب البند وجدول الطلعات."""
    ids_provider = None           # دالة ترجع معرّفات الطلعات المفلترة في الصفحة (None = بلا تقييد)

    def __init__(self):
        super().__init__()
        from .ui_dashboard import BarList, IndicatorCard          # استيراد متأخر (ui_dashboard يعتمد على ui)
        self._BarList, self._Card = BarList, IndicatorCard
        self.body = QVBoxLayout(); self.body.setSpacing(8)
        inner = QWidget(); inner.setLayout(self.body)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(inner)
        bar = QHBoxLayout()
        note = QLabel("الإحصائيات تتبع البحث والفلاتر أعلى الصفحة (البند، الفترة، الحالة...)."); note.setObjectName("pageSub")
        bar.addWidget(note, 1); bar.addWidget(make_button("تحديث", self.refresh, "gray"))
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 4, 0, 0); layout.setSpacing(4)
        layout.addLayout(bar); layout.addWidget(scroll, 1)

    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()

    @staticmethod
    def _series(rows: list[tuple[str, float]], color: str, name: str) -> list[dict]:
        # الأعمدة تتطلب أعدادًا صحيحة؛ الساعات والأميال تُقرَّب للرسم فقط (القيم الدقيقة في البطاقات)
        return [{"label": label, "series": [(name, color, int(round(value)), [])]} for label, value in rows]

    @safe
    def refresh(self) -> None:
        st = vo.statistics("all", scoped=True, voyage_ids=self.ids_provider() if self.ids_provider else None)      # الفترة والبند وغيرها من فلاتر الصفحة
        per = st["lifetime"]                                   # = كل النتائج المفلترة (لا فترة ثانية داخل اللوحة)
        self._clear()
        lab = QLabel("إحصائيات النتائج المفلترة (حسب الفلاتر أعلى الصفحة)"); lab.setObjectName("sectionTitle")
        self.body.addWidget(lab)
        counters = QHBoxLayout(); counters.setSpacing(12)
        for key, title, value, unit, color in (("voyage_hours", "إجمالي ساعات الإبحار", counter_text(per["hours"]), "ساعة", "#0d9488"),
                                               ("voyage_miles", "إجمالي أميال الإبحار", counter_text(per["miles"]), "ميل بحري", "#4f46e5"),
                                               ("voyage_total", "عدد طلعات الإبحار", counter_text(per["count"]), "طلعة", "#2563eb")):
            counters.addWidget(OdometerCard(key, title, value, unit, color), 1)
        holder = QWidget(); holder.setLayout(counters); self.body.addWidget(holder)
        by = per["by_state"]
        states = QLabel("   |   ".join(f"{vo.STATE_LABELS[k]}: {by[k]}" for k in (vo.COMPLETED, vo.ONGOING, vo.NEEDS_COMPLETION, vo.UPCOMING)))
        states.setObjectName("pageSub"); states.setAlignment(Qt.AlignmentFlag.AlignCenter); self.body.addWidget(states)
        if per["missing_hours"] or per["missing_miles"]:        # البيانات الناقصة تُعرض ولا تُهمَل
            note = QLabel(f"⚠ بيانات ناقصة (لطلعات بدأت): {per['missing_hours']} بدون ساعات إبحار، {per['missing_miles']} بدون أميال بحرية. لا تُحتسب كصفر في المجاميع.")
            note.setWordWrap(True); note.setStyleSheet("color: #d97706; font-weight: bold;")
            self.body.addWidget(note)
        if st["by_category"]:
            self.body.addWidget(self._BarList("توزيع الطلعات حسب البند",
                                              [{"label": n, "series": [("الطلعات", "#d97706", c, [])]} for n, c in st["by_category"]]))
        lab = QLabel(f"تفاصيل الطلعات ({len(st['voyages'])}) — اضغط مرتين على الطلعة لفتح تفاصيلها"); lab.setObjectName("sectionTitle")
        table = voyages_table(st["voyages"], with_members=True)
        table.itemDoubleClicked.connect(lambda it, t=table: self._open_voyage(t, it))
        self.body.addWidget(lab); self.body.addWidget(table); self.body.addStretch()

    @safe
    def _open_voyage(self, table, item) -> None:
        _open_voyage_from(table, item, self.window(), self.refresh)


def _days_ar(n: int) -> str:
    return "يوم واحد" if n == 1 else ("يومان" if n == 2 else f"{n} أيام" if n <= 10 else f"{n} يومًا")


def time_text(v: dict, now: datetime | None = None) -> str:
    """الوقت المتبقي/المنقضي بصياغة واضحة: «تبدأ بعد 3 أيام»، «جارية الآن»، «انتهت منذ 5 أيام»."""
    now = now or clock.now()
    key = v["state"]["key"]
    if key == vo.UPCOMING:
        d = (v["start_at"].date() - now.date()).days
        return "تبدأ اليوم" if d <= 0 else ("تبدأ غدًا" if d == 1 else f"تبدأ بعد {_days_ar(d)}")
    if key == vo.ONGOING:
        return "جارية الآن"
    if key == vo.NEEDS_COMPLETION:
        d = (now.date() - v["end_at"].date()).days
        return "انتهت اليوم" if d <= 0 else ("انتهت أمس" if d == 1 else f"انتهت منذ {_days_ar(d)}")
    return ""


def sort_key(v: dict):
    """الجارية أولًا، ثم القادمة الأقرب، ثم «تحتاج استكمال» الأقدم انتهاءً، ثم المكتملة الأحدث."""
    key = v["state"]["key"]
    if key in (vo.ONGOING, vo.UPCOMING):
        sub = v["start_at"].toordinal()
    elif key == vo.NEEDS_COMPLETION:
        sub = v["end_at"].toordinal()
    else:
        sub = -v["start_at"].toordinal()
    return STATE_ORDER_CARDS[key], sub


STATE_ORDER_CARDS = {vo.ONGOING: 0, vo.UPCOMING: 1, vo.NEEDS_COMPLETION: 2, vo.COMPLETED: 3}


class PersonStatsPanel(QWidget):
    """إحصائيات الأفراد: لكل فرد عدد الطلعات وإجمالي الساعات والمسافة (كاملة لكل مشارك دون تقسيم) مع تفاصيل طلعاته، وترتيب وتصفية وتصدير."""
    ids_provider = None

    def __init__(self):
        super().__init__()
        self.period = QComboBox(); self.period.setMinimumWidth(150)
        for key, label in vo.PERIODS.items():
            self.period.addItem(label, key)
        self.date_from, self.date_to = make_date_edit(), make_date_edit()
        self.custom = QWidget(); crow = QHBoxLayout(self.custom); crow.setContentsMargins(0, 0, 0, 0)
        for text, w in (("من", self.date_from), ("إلى", self.date_to)):
            crow.addWidget(QLabel(text)); crow.addWidget(w)
        self.custom.setVisible(False)
        self.sort = QComboBox()
        for key, label in vo.PERSON_SORTS.items():
            self.sort.addItem(label, key)
        self.branch = QComboBox(); self.branch.setMinimumWidth(130)
        self.search = QLineEdit(); self.search.setPlaceholderText("ابحث بالاسم أو الرتبة أو الفرع..."); self.search.setMinimumHeight(34)
        self.zero = QCheckBox("إظهار من بلا طلعات"); self.upcoming = QCheckBox("تضمين الطلعات القادمة")
        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.setInterval(300)
        self._timer.timeout.connect(self.refresh)
        self._persons: list[dict] = []
        self.period.currentIndexChanged.connect(self._period_changed)
        for combo in (self.sort, self.branch):
            combo.currentIndexChanged.connect(lambda _i: self.refresh())
        for box in (self.zero, self.upcoming):
            box.toggled.connect(lambda _c: self.refresh())
        self.date_from.dateChanged.connect(lambda *_a: self.refresh())
        self.date_to.dateChanged.connect(lambda *_a: self.refresh())
        self.search.textChanged.connect(lambda _t: self._timer.start())
        headers = ["#", "الفرد (الرتبة والاسم)", "التصنيف", "الفرع", "عدد الطلعات", "ساعات الإبحار", "الأميال البحرية", "ملاحظات"]
        self.table = QTableWidget(0, len(headers)); self.table.setHorizontalHeaderLabels(headers)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True); self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._show_details)
        self.note = QLabel("ⓘ")           # الشرح الطويل في التلميح لتوفير ارتفاع الصفحة
        self.note.setToolTip("تُحتسب ساعات ومسافة الطلعة كاملة لكل فرد شارك فيها دون تقسيم، فلا يصح جمع الأفراد للحصول على إجمالي السفينة. "
                             "القيم غير المسجلة تظهر «غير مسجل» ولا تُحتسب صفرًا. الفرد يُعدّ مرة واحدة مهما تكررت طلعاته.")
        self.note.setStyleSheet("color: #1d4ed8; font-size: 16px; font-weight: bold;")
        self.detail_title = QLabel(""); self.detail_title.setObjectName("sectionTitle")
        self.detail_box = QVBoxLayout()
        bar = QHBoxLayout(); lab = QLabel("الفترة:"); lab.setObjectName("fieldLabel")
        bar.addWidget(lab); bar.addWidget(self.period); bar.addWidget(self.custom)
        for text, w in (("الترتيب:", self.sort), ("الفرع:", self.branch)):
            l2 = QLabel(text); l2.setObjectName("fieldLabel"); bar.addWidget(l2); bar.addWidget(w)
        bar.addStretch()
        btn_export = make_button("📊 تصدير إحصائيات الأفراد (Excel)", self.export, "success"); btn_export.setEnabled(security.can("export"))
        bar.addWidget(btn_export); bar.addWidget(make_button("تحديث", self.refresh, "gray"))
        opts = QHBoxLayout(); opts.addWidget(self.search, 1); opts.addWidget(self.zero); opts.addWidget(self.upcoming); opts.addWidget(self.note)
        # تقارير الطاقم (Word / PDF): نوع التقرير + الفرد/الطلعة عند الحاجة، بالفترة والفرع المختارين أعلاه
        self.report_type = QComboBox()
        for key, label in crew_report.TYPES.items():
            self.report_type.addItem(label, key)
        self.report_person, self.report_voyage = QComboBox(), QComboBox()
        for c in (self.report_type, self.report_person, self.report_voyage):
            c.setMinimumWidth(190)
        self.report_person.setVisible(False); self.report_voyage.setVisible(False)
        self.report_type.currentIndexChanged.connect(lambda _i: self._report_type_changed())
        self.btn_word = make_button("📄 تصدير Word", lambda: self.export_report("word"), "success")
        self.btn_pdf = make_button("📕 تصدير PDF", lambda: self.export_report("pdf"), "success")
        for b in (self.btn_word, self.btn_pdf):
            b.setEnabled(security.can("export"))
        rep = QHBoxLayout(); rl = QLabel("تقرير:"); rl.setObjectName("fieldLabel")
        rep.addWidget(rl); rep.addWidget(self.report_type); rep.addWidget(self.report_person); rep.addWidget(self.report_voyage)
        rep.addStretch(); rep.addWidget(self.btn_word); rep.addWidget(self.btn_pdf)
        self.report_box = QWidget(); self.report_box.setLayout(rep); self.report_box.setVisible(False)       # تقارير Word/PDF: تُفتح عند الحاجة فقط
        self.btn_reports = make_button("📄 تقارير Word / PDF", lambda: self.report_box.setVisible(not self.report_box.isVisible()), "gray")
        bar.insertWidget(bar.count() - 2, self.btn_reports)
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 2, 0, 0); layout.setSpacing(4)
        layout.addLayout(bar); layout.addLayout(opts); layout.addWidget(self.report_box); layout.addWidget(self.table, 4)
        layout.addWidget(self.detail_title); layout.addLayout(self.detail_box, 1)

    def _period_changed(self) -> None:
        self.custom.setVisible(self.period.currentData() == "custom")
        self.refresh()

    def _args(self) -> dict:
        return {"period": self.period.currentData(), "custom_from": self.date_from.date().toPython(),
                "custom_to": self.date_to.date().toPython(), "sort_by": self.sort.currentData(),
                "branch_id": self.branch.currentData(), "text": self.search.text(),
                "include_zero": self.zero.isChecked(), "include_upcoming": self.upcoming.isChecked(), "scoped": True,
                "voyage_ids": self.ids_provider() if self.ids_provider else None}       # المرحلة 7: تتبع فلاتر الصفحة

    def _reload_branches(self) -> None:
        current = self.branch.currentData()
        branches = sv.lookup_list("branch", active_only=False)
        self.branch.blockSignals(True)
        self.branch.clear(); self.branch.addItem("كل الأفرع", None)
        for b in branches:
            self.branch.addItem(b.name, b.id)
        self.branch.setCurrentIndex(max(self.branch.findData(current), 0))
        self.branch.blockSignals(False)

    @safe
    def refresh(self) -> None:
        self._reload_branches()
        selected = None
        row = self.table.currentRow()
        if 0 <= row < len(self._persons):
            selected = self._persons[row]["person_id"]
        self._persons = vo.person_statistics(**self._args())["persons"]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._persons))
        for i, e in enumerate(self._persons):
            hours = "—" if not e["count"] else ("غير مسجل" if not e["hours_known"] else num_text(e["hours"]))
            miles = "—" if not e["count"] else ("غير مسجل" if not e["miles_known"] else num_text(e["miles"]))
            notes = "، ".join(x for x in (f"{e['missing_hours']} طلعة بلا ساعات" if e["missing_hours"] else "",
                                           f"{e['missing_miles']} طلعة بلا مسافة" if e["missing_miles"] else "",
                                           "" if e["is_active"] else "معطّل") if x)
            for j, text in enumerate((str(i + 1), e["label"], textutil.CREW_CATEGORIES.get(e["crew_category"], ""), e["branch"], str(e["count"]), hours, miles, notes)):
                item = QTableWidgetItem(text)
                if text == "غير مسجل" or (j == 7 and notes):
                    item.setForeground(QColor("#c62828" if text == "غير مسجل" else "#d97706"))
                self.table.setItem(i, j, item)
        self.table.blockSignals(False)
        index = next((i for i, e in enumerate(self._persons) if e["person_id"] == selected), -1)
        if index >= 0:
            self.table.selectRow(index)
        self._show_details()

    def _show_details(self) -> None:
        while self.detail_box.count():
            w = self.detail_box.takeAt(0).widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()
        row = self.table.currentRow()
        if not 0 <= row < len(self._persons):
            self.detail_title.setText("اختر فردًا لعرض تفاصيل طلعاته")
            return
        e = self._persons[row]
        self.detail_title.setText(f"طلعات {e['name']} ({e['count']}) — اضغط مرتين على الطلعة لفتح تفاصيلها")
        table = voyages_table(e["voyages"])
        table.itemDoubleClicked.connect(lambda it, t=table: self._open_voyage(t, it))
        self.detail_box.addWidget(table)

    @safe
    def _open_voyage(self, table, item) -> None:
        _open_voyage_from(table, item, self.window(), self.refresh)

    @safe
    def export(self) -> None:
        path = vo.export_person_statistics(**self._args())
        info(self, f"تم التصدير بنجاح\n{path}")

    def _report_type_changed(self) -> None:
        kind = self.report_type.currentData()
        self.report_person.setVisible(kind == "person"); self.report_voyage.setVisible(kind == "voyage")
        if kind == "person":
            self.report_person.clear(); self.report_person.addItem("اختر الفرد", None)
            for p in sv.lookup_list("person", active_only=True, pool="all"):
                self.report_person.addItem(p.label, p.id)
        if kind == "voyage":
            self.report_voyage.clear(); self.report_voyage.addItem("اختر الطلعة", None)
            for v in vo.list_voyages(""):
                self.report_voyage.addItem(f"{v['name']} — {v['start_at']:%Y-%m-%d}", v["id"])

    def report_data(self) -> dict:
        a = self._args()
        return crew_report.collect(self.report_type.currentData(), a["period"], a["custom_from"], a["custom_to"], a["branch_id"],
                                   self.report_person.currentData(), self.report_voyage.currentData(), a["include_upcoming"])

    @safe
    def export_report(self, fmt: str) -> None:
        data = self.report_data()
        path = crew_report.export_word(data) if fmt == "word" else crew_report.export_pdf(data)
        info(self, f"تم التصدير بنجاح\n{path}")


class VoyageStatsTabs(QTabWidget):
    """تبويب «الإحصاءات»: إحصائيات السفينة (الطلعات) وإحصائيات الأفراد."""

    def __init__(self):
        super().__init__()
        self.ship, self.people = VoyageStatsPanel(), PersonStatsPanel()
        self.ship.ids_provider = self.people.ids_provider = None
        self.addTab(self.ship, "إحصائيات السفينة"); self.addTab(self.people, "إحصائيات الأفراد")
        self.currentChanged.connect(lambda _i: self.refresh())

    def refresh(self) -> None:
        (self.ship if self.currentIndex() == 0 else self.people).refresh()


class VoyagesPage(QWidget):
    """طلعات الإبحار في بطاقات (مثل الزيارات): بيانات الطلعة، المكاتبات والإشارات المرتبطة، تقرير النجاح، كشف الطاقم،
    مع أزرار التصفية بالحالة (بأعداد تتحدث تلقائيًا) وتبويب الإحصاءات."""
    PAGE = 30
    changed = Signal()

    def __init__(self):
        super().__init__()
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: self.refresh())       # نطاق العرض الموحّد (الزر في الشريط العلوي المشترك)
        self.setObjectName("page")
        self.limit = self.PAGE
        self.voyages: list[dict] = []
        self.focus_id: int | None = None
        self.search_box = QLineEdit(); self.search_box.setPlaceholderText("ابحث باسم الطلعة أو موضوعها أو بندها...")
        self.search_box.setMinimumHeight(38)
        self._search_timer = QTimer(self); self._search_timer.setSingleShot(True); self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._reset)
        self.search_box.textChanged.connect(lambda _t: self._search_timer.start())
        self.category = QComboBox(); self.category.setMinimumWidth(160)
        self.dates = DateRangeFilter("تاريخ البداية:")
        for signal in (self.category.currentIndexChanged, self.dates.changed):
            signal.connect(lambda *_a: self._reset())
        self.segments = SegmentBar([("all", "📋  الكل"), (vo.UPCOMING, "📅  الطلعات القادمة"), (vo.ONGOING, "🛠  الطلعات الجارية"),
                                    (vo.COMPLETED, "✅  الطلعات المكتملة"), (vo.NEEDS_COMPLETION, "⚠  الطلعات التي تحتاج استكمالًا")], "all")
        self.segments.changed.connect(self._reset)
        # فلاتر إضافية داخل لوحة الفلاتر (مع البند والفترة الموجودين): المشارك، تقرير النجاح، كشف المشاركين، بيانات الإبحار
        self.person = QComboBox()
        self.report = QComboBox(); self.crew = QComboBox(); self.data = QComboBox()
        for combo, items in ((self.report, [("كل حالات التقرير", ""), ("بتقرير نجاح", "with"), ("بلا تقرير نجاح", "without")]),
                             (self.crew, [("كل كشوف المشاركين", ""), ("بمشاركين", "with"), ("بلا مشاركين", "without")]),
                             (self.data, [("كل بيانات الإبحار", ""), ("الساعات والأميال مسجلة", "complete"), ("ناقصة الساعات أو الأميال", "missing")])):
            for label, value in items:
                combo.addItem(label, value)
        for c in (self.person, self.report, self.crew, self.data):
            c.setMinimumWidth(170); c.currentIndexChanged.connect(lambda *_a: self._reset())
        panel = QWidget(); pl = QVBoxLayout(panel); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(8)
        row = QHBoxLayout()
        for label, w in (("البند", self.category), ("المشارك في الطلعة", self.person), ("تقرير النجاح", self.report),
                         ("كشف المشاركين", self.crew), ("بيانات الإبحار", self.data)):
            box = QVBoxLayout(); box.setSpacing(3); lab = QLabel(label); lab.setObjectName("fieldLabel"); box.addWidget(lab); box.addWidget(w); row.addLayout(box, 1)
        pl.addLayout(row)
        last = QHBoxLayout(); last.addWidget(self.dates, 1); last.addWidget(make_button("مسح الفلاتر", self.clear_filters, "gray")); pl.addLayout(last)
        self.filter_bar = FilterBar(panel)
        refresh_btn = make_button("تحديث", self._reset, "gray"); refresh_btn.setToolTip(REFRESH_TIP)
        self.btn_add = make_button("➕  إضافة طلعة", self.add, "success"); self.btn_add.setEnabled(security.can("create"))
        self.summary = QLabel(); self.summary.setObjectName("sectionTitle")
        self.body = QVBoxLayout(); self.body.setSpacing(10)
        inner = QWidget(); inner.setObjectName("page"); inner.setLayout(self.body)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(inner)
        sub = QLabel("كل طلعة في بطاقة: بياناتها ومكاتباتها وإشاراتها وتقرير نجاحها وكشف طاقمها. تُحسب الحالة تلقائيًا ولا تُختار يدويًا.")
        sub.setObjectName("pageSub")
        titles = QVBoxLayout(); titles.setSpacing(0); titles.addWidget(page_title("طلعات الإبحار")); titles.addWidget(sub)
        top = QHBoxLayout(); top.addLayout(titles); top.addStretch(); top.addWidget(self.filter_bar.button); top.addWidget(refresh_btn); top.addWidget(self.btn_add)
        body = QWidget()
        layout = QVBoxLayout(body); layout.setContentsMargins(0, 10, 0, 0); layout.setSpacing(10)
        layout.addWidget(self.segments)
        layout.addWidget(self.summary); layout.addWidget(self.scroll, 1)
        self.stats = VoyageStatsTabs()
        self.stats.ship.ids_provider = self.stats.people.ids_provider = lambda: {v["id"] for v in self.voyages}   # الإحصاءات تتبع الفلاتر
        self.tabs = QTabWidget()
        self.tabs.addTab(body, "الطلعات"); self.tabs.addTab(self.stats, "الإحصاءات")
        self.tabs.currentChanged.connect(lambda _i: self.refresh())
        outer = QVBoxLayout(self); outer.setContentsMargins(18, 12, 18, 12); outer.setSpacing(10)
        outer.addLayout(top); outer.addWidget(self.search_box); outer.addWidget(self.filter_bar.card); outer.addWidget(self.tabs, 1)
        self._reload_categories(); self._reload_people()

    def _reload_categories(self) -> None:
        current = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("كل البنود", None)
        for c in sv.lookup_list("voyage_category", active_only=False):      # البنود الموقوفة تبقى للتصفية في الطلعات القديمة
            self.category.addItem(c.name + ("" if c.is_active else " (موقوف)"), c.id)
        idx = self.category.findData(current)
        self.category.setCurrentIndex(idx if idx >= 0 else 0)
        self.category.blockSignals(False)

    def _reload_people(self) -> None:
        current = self.person.currentData()
        self.person.blockSignals(True); self.person.clear(); self.person.addItem("كل المشاركين", None)
        for p in sv.lookup_list("person", active_only=False, pool="all"):
            self.person.addItem(p.label + ("" if p.is_active else " (معطّل)"), p.id)
        idx = self.person.findData(current)
        self.person.setCurrentIndex(idx if idx >= 0 else 0); self.person.blockSignals(False)

    def clear_filters(self, emit: bool = True) -> None:
        for c in (self.category, self.person, self.report, self.crew, self.data):
            c.blockSignals(True); c.setCurrentIndex(0); c.blockSignals(False)
        self.dates.clear()
        self.search_box.blockSignals(True); self.search_box.clear(); self.search_box.blockSignals(False)   # المرحلة 6: يمسح نص البحث أيضًا
        self._search_timer.stop()
        if emit:
            self._reset()

    def _reset(self) -> None:
        self.limit = self.PAGE
        self.refresh()

    def _more(self) -> None:
        self.limit += self.PAGE
        self.refresh()

    def _clear(self) -> None:
        while self.body.count():
            item = self.body.takeAt(0)
            w = item.widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()

    def show_target(self, target: str) -> None:
        """للوصول من لوحة المعلومات: «stats» لتبويب الإحصاءات، أو مفتاح حالة لعرض الطلعات بتلك الحالة."""
        if target == "stats":
            self.tabs.setCurrentIndex(1)
            self.refresh()
            return
        self.tabs.setCurrentIndex(0)
        self.clear_filters(emit=False)
        self.search_box.blockSignals(True); self.search_box.clear(); self.search_box.blockSignals(False)
        self.segments.set_value(target if target in vo.STATE_LABELS else "all", emit=False)
        self._reset()

    @safe
    def refresh(self) -> None:
        self._reload_categories(); self._reload_people()
        a, b = self.dates.values()
        self.filter_bar.set_active(sum(1 for v in (self.category.currentData(), self.person.currentData(), self.report.currentData(),
                                                   self.crew.currentData(), self.data.currentData(), a, b) if v))
        rows = vo.list_voyages(self.search_box.text(), self.category.currentData(), None, a, b, with_links=True, scoped=True)
        self.voyages = sorted(vo.filter_voyages(rows, self.person.currentData(), self.report.currentData(), self.crew.currentData(),
                                                self.data.currentData()), key=sort_key)
        if self.tabs.currentIndex() == 1:                         # تبويب الإحصاءات: يتبع البحث والفلاتر (لا تبويب الحالة)
            self.stats.refresh()
            return
        counts = {"all": len(self.voyages)}
        for key in vo.STATE_LABELS:
            counts[key] = sum(1 for v in self.voyages if v["state"]["key"] == key)
        self.segments.set_counts(counts)                            # الأعداد تتحدث مع كل تحديث/إضافة/تعديل/تغيّر حالة
        seg = self.segments.value()
        shown = [v for v in self.voyages if seg == "all" or v["state"]["key"] == seg]
        self._clear()
        self.summary.setText(self._totals_text(shown))              # المرحلة 7: أعداد وساعات وأميال النتائج المفلترة المعروضة فقط
        if not shown:
            empty = QLabel("لا توجد طلعات مطابقة."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        for v in shown[:self.limit]:
            self.body.addWidget(self.card(v))
        if len(shown) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(shown) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)

    @staticmethod
    def _totals_text(shown: list[dict]) -> str:
        if not shown:
            return ""
        t = vo.summarize(shown)
        text = f"{t['count']} طلعة   |   ساعات الإبحار: {num_text(t['hours'])}   |   الأميال البحرية: {num_text(t['miles'])}"
        if t["missing_hours"] or t["missing_miles"]:               # الناقص لا يُحسب صفرًا: يُذكر صراحةً
            text += f"   (⚠ {t['missing_hours']} بلا ساعات، {t['missing_miles']} بلا أميال)"
        return text

    # ---------------------------------------------------------------- البطاقة
    @staticmethod
    def _box(title: str) -> tuple[QFrame, QVBoxLayout]:
        """صندوق صغير بعنوان (بنفس نمط صندوق سجلات الزيارة) بهوامش مضغوطة لتقليل ارتفاع البطاقة."""
        box = QFrame(); box.setStyleSheet("QFrame { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }")
        lay = QVBoxLayout(box); lay.setContentsMargins(8, 5, 8, 5); lay.setSpacing(3)
        head = QLabel(title); head.setStyleSheet("font-weight: bold; font-size: 12px; border: none; background: transparent;")
        lay.addWidget(head)
        return box, lay

    @staticmethod
    def _note(text: str, color: str = "#64748b", bold: bool = False) -> QLabel:
        lab = QLabel(text); lab.setWordWrap(True)
        lab.setStyleSheet(f"border: none; background: transparent; color: {color};{' font-weight: bold;' if bold else ''}")
        return lab

    def _row(self, text: QLabel, *buttons) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(4); row.addWidget(text, 1)
        for b in buttons:
            row.addWidget(b)
        return row

    @staticmethod
    def _mini(text: str, slot, style: str = "gray", tip: str = "", enabled: bool = True):
        """زر مضغوط (ارتفاع صغير) للبطاقات."""
        b = make_button(text, slot, style)
        b.setStyleSheet("padding: 2px 8px; font-size: 12px; min-height: 0px;")
        b.setMaximumHeight(26); b.setEnabled(enabled)
        if tip:
            b.setToolTip(tip)
        return b

    def card(self, v: dict) -> QFrame:
        """بطاقة مضغوطة بنمط الزيارات: رأس (الاسم/البند/الحالة/الوقت)، سطران للبيانات، ثم صناديق صغيرة متجاورة
        (تقرير النجاح | كشف الطاقم | الإبحار الفعلي) و(المكاتبات | الإشارات المرتبطة)، وأزرار التفاصيل/التعديل/الحذف."""
        vid, can = v["id"], security.can("edit")
        fg, _bg = STATE_COLORS[v["state"]["key"]]
        card = QFrame(); card.setObjectName("pcard")
        card.setStyleSheet(f"QFrame#pcard {{ background: white; border: 1px solid #e2e8f0; border-right: 6px solid {fg}; border-radius: 12px; }}")
        lay = QVBoxLayout(card); lay.setContentsMargins(12, 8, 12, 8); lay.setSpacing(5)
        head = QHBoxLayout(); head.setSpacing(8)
        title = QLabel(f"⚓  {v['name']}"); title.setStyleSheet("font-size: 15px; font-weight: bold; color: #0f172a;")
        cat = QLabel(v["category"] + (f" — رقم {v['item_number']}" if v.get("item_number") else "") + ("" if v["category_active"] else " (موقوف)"))
        cat.setStyleSheet("background: #e0e7ff; color: #3730a3; border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        badge = QLabel(v["state"]["label"]); badge.setStyleSheet(f"background: {fg}; color: white; border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        when = QLabel(time_text(v)); when.setStyleSheet(f"color: {fg}; font-weight: bold; font-size: 13px;")
        comp = v["completion"]
        prog = QLabel(f"الاستكمال: {comp['done']} / {comp['total']} — {comp['percent']}%"); prog.setObjectName("pageSub")
        for w in (title, cat, badge, when):
            head.addWidget(w)
        head.addStretch(); head.addWidget(prog)
        lay.addLayout(head)
        line1 = QLabel(f"الموضوع: {v['topic']}   |   البداية: {fmt_dt(v['start_at'])}   |   النهاية: {fmt_dt(v['end_at'])}")
        line1.setWordWrap(True); line1.setStyleSheet("font-size: 13px;"); lay.addWidget(line1)
        extra = []
        missing = [label for key, label in vo.REQUIREMENTS if not v["requirements"][key]]
        if v["state"]["key"] == vo.NEEDS_COMPLETION:
            extra.append(("⚠ الناقص لاستكمال الطلعة: " + "، ".join(missing), "#c62828"))
        elif v["state"]["key"] == vo.COMPLETED:
            extra.append(("✔ اكتملت جميع المتطلبات", "#15803d"))
        extra += [(f"⚠ {w}", "#d97706") for w in v["warnings"]]
        if v["notes"]:
            extra.append((f"ملاحظات: {v['notes']}", "#64748b"))
        for text, color in extra:
            lay.addWidget(self._note(text, color, color != "#64748b"))
        # ----- الصف الأول: تقرير النجاح | كشف الطاقم | الإبحار الفعلي
        top = QHBoxLayout(); top.setSpacing(6)
        box, bl = self._box("🏁 تقرير النجاح")
        rep = v["report"]
        if rep is None:
            bl.addWidget(self._note("لم يُعيَّن بعد (مكاتبة صادرة)", "#c62828"))
            bl.addLayout(self._btns(self._mini("إضافة تقرير النجاح", lambda _c=False, i=vid: self._act(act_assign_report, i), "success", enabled=can)))
        else:
            ok = rep["valid"]
            bl.addWidget(self._note(f"صادر رقم {rep['number']}: {rep['title']}" if ok else
                                    f"⚠ لم يعد صالحًا ({rep['problem']}) ولا يُحتسب", "#15803d" if ok else "#c62828", True))
            btns = [self._mini("📎 فتح", lambda _c=False, i=vid: act_open_report(self.window(), i))] if ok else []
            btns += [self._mini(cap, lambda _c=False, i=vid, f=fn: self._act(f, i), enabled=can)
                     for cap, fn in (("استبدال", act_assign_report), ("إزالة", act_remove_report))]
            bl.addLayout(self._btns(*btns))
        top.addWidget(box, 1)
        box, bl = self._box("📋 كشف الطاقم")
        link = v["crew_list_link"]
        if not link:
            bl.addWidget(self._note("لم يُضَف بعد (ملف Word أو PDF)", "#c62828"))
            bl.addLayout(self._btns(self._mini("إضافة كشف الطاقم", lambda _c=False, i=vid: self._act(act_set_crew, i), "success", enabled=can)))
        else:
            bl.addWidget(self._note(link, "#15803d", True))
            bl.addLayout(self._btns(self._mini("📎 فتح", lambda _c=False, i=vid: act_open_crew(self.window(), i)),
                                    *[self._mini(cap, lambda _c=False, i=vid, f=fn: self._act(f, i), enabled=can)
                                      for cap, fn in (("تغيير", act_set_crew), ("إزالة", act_remove_crew))]))
        top.addWidget(box, 1)
        box, bl = self._box("⏱ الإبحار الفعلي")
        hours = "لم تُدخَل" if v["sea_hours"] is None else num_text(v["sea_hours"])
        miles = "لم تُدخَل" if v["nautical_miles"] is None else num_text(v["nautical_miles"])
        missing_sea = v["sea_hours"] is None or v["nautical_miles"] is None
        bl.addWidget(self._note(f"ساعات الإبحار: {hours}   |   الأميال البحرية: {miles}", "#c62828" if missing_sea else "#15803d", True))
        bl.addLayout(self._btns(self._mini("تسجيل ساعات الإبحار والأميال", lambda _c=False, i=vid: self._act(act_set_sea_data, i),
                                           "success" if missing_sea else "gray", enabled=can)))
        top.addWidget(box, 1)
        lay.addLayout(top)
        # ----- الصف الثاني: المكاتبات المرتبطة | الإشارات المرتبطة
        second = QHBoxLayout(); second.setSpacing(6)
        for kind, title_ in (("correspondence", "المكاتبات المرتبطة"), ("signal", "الإشارات المرتبطة")):
            items = v[kind]
            box, bl = self._box(f"{title_} ({len(items)})")
            ref: dict = {}
            add = self._mini("➕ إضافة مكاتبة" if kind == "correspondence" else "➕ إضافة إشارة",
                             lambda _c=False, i=vid, k=kind, r=ref: link_menu(self.window(), r["b"], i, k, self._changed), enabled=can)
            ref["b"] = add
            bl.addLayout(self._btns(add))
            if not items:
                bl.addWidget(self._note("لا توجد سجلات مرتبطة."))
            for it in items:
                text = self._note(f"{it['type']} رقم {it['number']}: {it['title']}", "#0f172a")
                bl.addLayout(self._row(text, self._mini("📎", lambda _c=False, x=it: act_open_link(self.window(), x), tip="فتح المرفق"),
                                       self._mini("✖", lambda _c=False, i=vid, x=it: self._act(act_remove_link, i, x), tip="فك الربط", enabled=can)))
            second.addWidget(box, 1)
        members = v.get("members", [])
        box, bl = self._box(f"👥 الأفراد المشاركون ({len(members)})")
        row = QHBoxLayout(); row.setSpacing(6)             # المرحلة 7: ملخص أعداد فقط (الأسماء في التفاصيل) وسطر واحد لتقليل الارتفاع
        row.addWidget(self._note(vo.crew_text(v.get("crew") or vo.crew_counts(members)) if members else "لم يُحدَّد مشاركون بعد.",
                                 "#14284b" if members else "#64748b", bool(members)), 1)
        row.addWidget(self._mini("إدارة المشاركين", lambda _c=False, i=vid: self._act(act_edit_members, i),
                                 "success" if not members else "gray", enabled=can))
        bl.addLayout(row)
        second.addWidget(box, 1)
        lay.addLayout(second)
        foot = QHBoxLayout(); foot.setSpacing(6)
        foot.addWidget(self._mini("📄 التفاصيل", lambda _c=False, i=vid: self.open_details(i)))
        foot.addWidget(self._mini("✏ تعديل", lambda _c=False, i=vid: self.edit(i), enabled=can))
        if security.can("delete"):                                   # الحذف للمدير فقط (ويُفحص أيضًا في الخدمة)
            foot.addWidget(self._mini("🗑 حذف", lambda _c=False, x=v: self.delete(x), "danger"))
        foot.addStretch()
        lay.addLayout(foot)
        return card

    @staticmethod
    def _btns(*buttons) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(4)
        for b in buttons:
            row.addWidget(b)
        row.addStretch()
        return row

    # ---------------------------------------------------------------- الإجراءات
    def _changed(self) -> None:
        self.refresh()
        self.changed.emit()

    def _act(self, fn, *args) -> None:
        """ينفّذ إجراءً مشتركًا (يرجع True لو تغيّر شيء) ثم يحدّث البطاقات والأعداد."""
        if fn(self.window(), *args):
            self._changed()

    @safe
    def add(self) -> None:
        if VoyageDialog(self.window()).exec():
            self._changed()

    @safe
    def edit(self, voyage_id: int) -> None:
        if VoyageDialog(self.window(), voyage_id).exec():
            self._changed()

    @safe
    def open_details(self, voyage_id: int) -> None:
        VoyageDetailsDialog(self.window(), voyage_id).exec()
        self._changed()

    @safe
    def delete(self, v: dict) -> None:
        if ask(self, f"حذف الطلعة «{v['name']}»؟\nلا يُحذف أي مكاتبة أو إشارة أو ملف مرتبط بها."):
            vo.delete_voyage(v["id"])
            self._changed()
