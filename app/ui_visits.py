"""صفحة «الزيارات»: بطاقات مثل مركز المتابعة، تحت كل زيارة مكاتباتها وإشاراتها (وارد/صادر) وتقرير نجاحها."""
from __future__ import annotations

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget)

from . import security, services as sv, visits as vs
from .ui import (REFRESH_TIP, DateRangeFilter, FilterBar, LookupPicker, MultiSelect, SegmentBar, SelectRecordDialog, ask, fmt, info, make_button,
                 make_date_edit, open_record_attachments, page_title, safe)

STATE_COLORS = {vs.TODAY: "#d97706", vs.ONGOING: "#0f766e", vs.UPCOMING: "#1d4ed8",
                vs.NEEDS_REPORT: "#c62828", vs.COMPLETED: "#15803d"}
STATE_ORDER = {vs.TODAY: 0, vs.ONGOING: 1, vs.UPCOMING: 2, vs.NEEDS_REPORT: 3, vs.COMPLETED: 4}
KIND_NAMES = {"correspondence": "مكاتبة", "signal": "إشارة"}


def _filter_combo(items: list[tuple[str, object]]) -> QComboBox:
    combo = QComboBox()
    for label, data in items:
        combo.addItem(label, data)
    return combo


def time_text(v: dict) -> str:
    """الوقت المتبقي/المنقضي بصياغة واضحة: «بعد 10 أيام»، «اليوم»، «جارية — تنتهي بعد 3 أيام»، «انتهت منذ 5 أيام»."""
    st = v["state"]; d = st["days"]

    def days(n: int) -> str:
        return "يوم واحد" if n == 1 else ("يومان" if n == 2 else f"{n} أيام" if n <= 10 else f"{n} يومًا")

    if st["key"] == vs.UPCOMING:
        return "غدًا" if d == 1 else f"بعد {days(d)}"
    if st["key"] == vs.TODAY:
        return "موعدها اليوم" if v["end_date"] == v["start_date"] else "بدأت اليوم"
    if st["key"] == vs.ONGOING:
        return "تنتهي اليوم" if d == 0 else f"جارية — تنتهي بعد {days(d)}"
    if st["key"] == vs.NEEDS_REPORT:
        return "انتهت أمس" if d == 1 else f"انتهت منذ {days(d)}"
    return ""


def sort_key(v: dict):
    key = v["state"]["key"]
    if key in (vs.TODAY, vs.ONGOING, vs.UPCOMING):
        sub = v["start_date"].toordinal()                 # الأقرب موعدًا أولًا
    elif key == vs.NEEDS_REPORT:
        sub = v["end_date"].toordinal()                   # الأقدم انتهاءً (الأكثر تأخرًا) أولًا
    else:
        sub = -v["start_date"].toordinal()                # المكتملة: الأحدث أولًا
    return STATE_ORDER[key], sub


class VisitDialog(QDialog):
    """إضافة / تعديل زيارة: الشركة، التوصيف، الموضوع، من تاريخ إلى تاريخ، النطاق (أفرع/أقسام/ضباط أو عامة)، المسؤول."""

    def __init__(self, parent, visit_id: int | None = None):
        super().__init__(parent)
        self.visit_id = visit_id
        self.saved_id: int | None = None
        self.setWindowTitle("تعديل زيارة" if visit_id else "إضافة زيارة")
        self.resize(640, 700)
        self.company = LookupPicker("company", "الشركة")
        self.vtype = LookupPicker("visit_type", "توصيف الزيارة")
        self.subject = QPlainTextEdit(); self.subject.setFixedHeight(70)
        self.start, self.end = make_date_edit(), make_date_edit()
        self.start.dateChanged.connect(lambda d: self.end.setDate(d) if self.end.date() < d else None)
        self.general = QCheckBox("زيارة عامة للمكان (بدون فرع أو قسم أو ضابط محدد)")
        self.branches = MultiSelect("branch", "الأفرع")
        self.departments = MultiSelect("department", "الأقسام", self.branches)
        self.branches.changed.connect(self.departments.prune_to_branches)
        self.officers = MultiSelect("person", "الضباط")
        self.positions = MultiSelect("position", "الأعمال الإضافية")            # المرحلة 8: ربط الزيارة بعمل إضافي من القائمة الموجودة
        self.responsible = LookupPicker("person", "المسؤول عن الزيارة")
        self.owner = QComboBox(); self.owner.setMinimumHeight(34)             # مسؤول تقرير النجاح (من جهات الزيارة)
        for w in (self.branches, self.departments, self.officers, self.positions):
            w.changed.connect(self._reload_owners)
        self.responsible.combo.currentIndexChanged.connect(self._reload_owners)
        self.notes = QPlainTextEdit(); self.notes.setFixedHeight(60)
        self.general.toggled.connect(self._scope_changed)

        form = QFormLayout()
        for label, widget in (("الشركة *", self.company), ("توصيف الزيارة", self.vtype),
                              ("موضوع / وصف الزيارة *", self.subject), ("من تاريخ *", self.start), ("إلى تاريخ", self.end),
                              ("", self.general), ("الأفرع", self.branches), ("الأقسام", self.departments),
                              ("الضباط", self.officers), ("الأعمال الإضافية", self.positions),
                              ("المسؤول عن الزيارة", self.responsible), ("مسؤول تقرير النجاح", self.owner), ("ملاحظات", self.notes)):
            lab = QLabel(label); lab.setObjectName("fieldLabel"); form.addRow(lab, widget)
        row = QHBoxLayout()
        btn_save = make_button("حفظ", self.save, "success"); btn_save.setDefault(True)
        row.addWidget(btn_save)
        row.addWidget(make_button("إلغاء", self.reject, "gray"))
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(page_title("تعديل زيارة" if visit_id else "زيارة جديدة"))
        layout.addWidget(QLabel("حدّد فرعًا أو أكثر، أو قسمًا أو أكثر، أو ضباطًا، أو اجعل الزيارة عامة. المكاتبات والإشارات تُربط بعد الحفظ."))
        layout.addLayout(form)
        layout.addLayout(row)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save)
        if visit_id:
            self._load(vs.get_visit(visit_id))

    def _scope_changed(self, general: bool) -> None:
        for w in (self.branches, self.departments, self.officers, self.positions):
            w.setEnabled(not general)
        self._reload_owners()

    def _reload_owners(self, *_a) -> None:
        """مسؤول التقرير يُختار من جهات الزيارة المحددة الآن (وبينها المسؤول عن الزيارة)؛ إن زالت جهته من الاختيار يُفرَّغ."""
        keep = self.owner.currentData()
        chosen: list[tuple[str, int, str]] = []
        if not self.general.isChecked():
            for ttype, field in (("branch", self.branches), ("department", self.departments),
                                 ("person", self.officers), ("position", self.positions)):
                names = field.names()
                chosen += [(ttype, i, names.get(i, f"#{i}")) for i in field.value()]
        rid = self.responsible.value()
        if rid and not any(t == "person" and i == rid for t, i, _n in chosen):
            chosen.append(("person", rid, self.responsible.combo.currentText()))
        self.owner.blockSignals(True)
        self.owner.clear(); self.owner.addItem("— غير محدد —", None)
        for ttype, i, name in chosen:
            self.owner.addItem(f"{sv.DIST_TARGETS[ttype][1]}: {name}", f"{ttype}:{i}")
        idx = self.owner.findData(keep)
        self.owner.setCurrentIndex(idx if idx >= 0 else 0)
        self.owner.blockSignals(False)

    def _load(self, v: dict) -> None:
        self.company.set_value(v["company_id"], v["company"])
        self.vtype.set_value(v["visit_type_id"], v["visit_type"])
        self.responsible.set_value(v["responsible_person_id"], v["responsible"])
        self.subject.setPlainText(v["subject"]); self.notes.setPlainText(v["notes"])
        self.start.setDate(QDate(v["start_date"].year, v["start_date"].month, v["start_date"].day))
        self.end.setDate(QDate(v["end_date"].year, v["end_date"].month, v["end_date"].day))
        for field, ttype in ((self.branches, "branch"), (self.departments, "department"), (self.officers, "person"),
                             (self.positions, "position")):
            field.set_value([t["id"] for t in v["targets"] if t["type"] == ttype])
        self.general.setChecked(v["is_general"])
        self._reload_owners()
        if v.get("report_owner"):
            o = f'{v["report_owner"]["type"]}:{v["report_owner"]["id"]}'
            if self.owner.findData(o) < 0:                                           # مسؤول محفوظ لم يعد ضمن الاختيار: يبقى ظاهرًا ليُصحَّح
                self.owner.addItem(f"{v['report_owner']['text']}", o)
            self.owner.setCurrentIndex(self.owner.findData(o))

    @safe
    def save(self) -> None:
        data = {"company_id": self.company.value(), "visit_type_id": self.vtype.value(),
                "subject": self.subject.toPlainText(), "start_date": self.start.date().toPython(),
                "end_date": self.end.date().toPython(), "is_general": self.general.isChecked(),
                "responsible_person_id": self.responsible.value(), "notes": self.notes.toPlainText()}
        owner = self.owner.currentData()
        data["report_owner_type"], data["report_owner_id"] = (owner.split(":")[0], int(owner.split(":")[1])) if owner else (None, None)
        targets = {"branch": self.branches.value(), "department": self.departments.value(), "person": self.officers.value(),
                   "position": self.positions.value()}
        self.saved_id = vs.save_visit(data, self.visit_id, targets)
        self.accept()


class VisitLinksBox(QWidget):
    """حقل «تخص زيارة» في نموذج المكاتبة/الإشارة: يربط السجل بزيارة أو أكثر (والصادر قد يكون تقرير نجاح الزيارة).
    الربط يُنفَّذ عند حفظ السجل (apply). إلغاء التحديد يفك ارتباط السجل بكل الزيارات عند الحفظ."""

    def __init__(self, cid: int | None, kind: str, is_outgoing):
        super().__init__()
        self.cid, self.kind, self.is_outgoing = cid, kind, is_outgoing
        self.links: list[tuple[int, str]] = []          # المطلوب: (رقم الزيارة، الدور)
        self.existing: set[tuple[int, str]] = set()     # المحفوظ حاليًا في القاعدة
        self.labels: dict[int, str] = {}
        self.check = QCheckBox("هذا السجل يخص زيارة")
        self.panel = QWidget()
        self.combo = QComboBox(); self.combo.setMinimumHeight(34)
        self.report = QCheckBox("هذا الصادر هو تقرير نجاح الزيارة")
        self.btn_add = make_button("إضافة للقائمة", lambda _c=False: self._add(), "gray")
        self.btn_new = make_button("🏢  زيارة جديدة...", self._new, "success")
        self.btn_new.setEnabled(security.can("create"))
        self.list = QListWidget(); self.list.setFixedHeight(90)
        self.btn_remove = make_button("إزالة المحدد", self._remove, "gray")
        row1 = QHBoxLayout(); row1.addWidget(self.combo, 1); row1.addWidget(self.btn_add); row1.addWidget(self.btn_new)
        row2 = QHBoxLayout(); row2.addWidget(self.report); row2.addStretch(); row2.addWidget(self.btn_remove)
        pl = QVBoxLayout(self.panel); pl.setContentsMargins(0, 0, 0, 0)
        pl.addLayout(row1); pl.addLayout(row2); pl.addWidget(self.list)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.check); lay.addWidget(self.panel)
        self.check.toggled.connect(self.panel.setVisible)
        self._reload_visits()
        if cid:
            for x in vs.visits_of_record(kind, cid):
                self.existing.add((x["visit_id"], x["role"]))
                self.labels.setdefault(x["visit_id"], f"{x['company']} ({fmt(x['start_date'])})")
            self.links = sorted(self.existing)
        self.check.setChecked(bool(self.links))
        self.panel.setVisible(self.check.isChecked())
        self._show()
        self.set_outgoing()

    def _reload_visits(self, select: int | None = None) -> None:
        self.combo.clear()
        self.combo.addItem("— اختر زيارة —", None)
        for v in vs.list_visits():
            self.labels[v["id"]] = f"{v['company']} ({fmt(v['start_date'])})"
            self.combo.addItem(f"{v['company']} — {v['subject'][:40]} ({fmt(v['start_date'])}) — {v['state']['label']}", v["id"])
        if select:
            self.combo.setCurrentIndex(self.combo.findData(select))

    def set_outgoing(self) -> None:
        """تقرير النجاح للصادر فقط؛ لو تحوّل السجل إلى وارد تُسقَط روابط «تقرير النجاح» لأنها غير صالحة له."""
        out = bool(self.is_outgoing())
        self.report.setVisible(out)
        if not out:
            self.report.setChecked(False)
            self.links = [l for l in self.links if l[1] != vs.ROLE_REPORT]
            self._show()

    def _show(self) -> None:
        self.list.clear()
        for vid, role in self.links:
            text = f"🏢 {self.labels.get(vid, vid)}" + ("   🏁 تقرير نجاح الزيارة" if role == vs.ROLE_REPORT else "")
            item = QListWidgetItem(text); item.setData(Qt.ItemDataRole.UserRole, (vid, role))
            self.list.addItem(item)

    def _add(self, vid: int | None = None) -> None:
        if vid is None:
            vid = self.combo.currentData()
        if not vid:
            info(self, "اختر زيارة من القائمة أو أنشئ زيارة جديدة.")
            return
        role = vs.ROLE_REPORT if (self.is_outgoing() and self.report.isChecked()) else vs.ROLE_RELATED
        if (vid, role) in self.links:
            info(self, "هذه الزيارة مضافة بنفس النوع بالفعل.")
            return
        self.links.append((vid, role))
        self.check.setChecked(True)
        self._show()

    @safe
    def _new(self) -> None:
        dlg = VisitDialog(self.window())
        if dlg.exec() and dlg.saved_id:
            self._reload_visits(dlg.saved_id)
            self._add(dlg.saved_id)

    def _remove(self) -> None:
        item = self.list.currentItem()
        if item is None:
            info(self, "اختر زيارة من القائمة أولًا.")
            return
        self.links.remove(item.data(Qt.ItemDataRole.UserRole))
        self._show()

    def value(self) -> list[tuple[int, str]]:
        return list(self.links) if self.check.isChecked() else []

    def apply(self, record_id: int) -> list[str]:
        """بعد حفظ السجل: يربط الجديد ويفك المحذوف. يرجع رسائل أي ربط تعذّر (السجل نفسه يكون قد حُفظ)."""
        wanted, errors = set(self.value()), []
        for vid, role in sorted(self.existing - wanted):
            try:
                vs.unlink_record(vid, self.kind, record_id, role)
                self.existing.discard((vid, role))
            except security.AppError as exc:
                errors.append(str(exc))
        for vid, role in sorted(wanted - self.existing):
            try:
                vs.link_record(vid, self.kind, record_id, role)
                self.existing.add((vid, role))
            except security.AppError as exc:
                errors.append(str(exc))
        return errors


class VisitsPage(QWidget):
    """الزيارات القادمة والجارية والمنتهية، الأقرب موعدًا أولًا، وتحتها سجلاتها وتقرير نجاحها."""
    PAGE = 30
    changed = Signal()

    def __init__(self):
        super().__init__()
        from .ui_scope import follow_scope
        follow_scope(self, lambda _m: self.refresh())       # نطاق العرض الموحّد (الزر في الشريط العلوي المشترك)
        self.setObjectName("page")
        self.limit = self.PAGE
        self.search_box = QLineEdit(); self.search_box.setPlaceholderText("ابحث بشركة أو موضوع أو مسؤول أو رقم مكاتبة...")
        self.search_box.setMinimumHeight(38)
        self._search_timer = QTimer(self); self._search_timer.setSingleShot(True); self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._reset)                 # لا بحث مع كل حرف: ينتظر توقف الكتابة
        self.search_box.textChanged.connect(lambda _t: self._search_timer.start())
        self.segments = SegmentBar([("all", "📋  الكل"), ("upcoming", "📅  قادمة"), ("ongoing", "🛠  جارية"),
                                    ("needs_report", "⚠  تحتاج تقريرًا"), ("completed", "✅  مكتملة"),
                                    ("followup", "🔔  تحتاج متابعة")], "all")
        self.segments.changed.connect(self._reset)
        # لوحة الفلاتر (بنفس تجربة مركز المتابعة): زر فتح/إغلاق + بطاقة مطوية. تعمل مع البحث والحالات.
        self.f_company, self.f_type, self.f_person, self.f_branch, self.f_dept = QComboBox(), QComboBox(), QComboBox(), QComboBox(), QComboBox()
        self.f_scope = _filter_combo([("كل النطاقات", ""), ("زيارة عامة", "general"), ("زيارة محددة الأهداف", "specific")])
        self.f_report = _filter_combo([("كل حالات التقرير", ""), ("بتقرير نجاح", "with"), ("بلا تقرير نجاح", "without")])
        self.f_dates = DateRangeFilter("فترة الزيارة:")
        for c in (self.f_company, self.f_type, self.f_person, self.f_branch, self.f_dept, self.f_scope, self.f_report):
            c.setMinimumWidth(170); c.currentIndexChanged.connect(lambda *_a: self._reset())
        self.f_dates.changed.connect(self._reset)
        panel = QWidget(); pl = QVBoxLayout(panel); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(8)
        for items in ([("الشركة", self.f_company), ("التوصيف", self.f_type), ("الشخص (المسؤول أو المستهدف)", self.f_person)],
                      [("الفرع", self.f_branch), ("القسم", self.f_dept), ("النطاق", self.f_scope), ("تقرير النجاح", self.f_report)]):
            row = QHBoxLayout()
            for label, w in items:
                box = QVBoxLayout(); box.setSpacing(3); lab = QLabel(label); lab.setObjectName("fieldLabel"); box.addWidget(lab); box.addWidget(w); row.addLayout(box, 1)
            pl.addLayout(row)
        last = QHBoxLayout(); last.addWidget(self.f_dates, 1); last.addWidget(make_button("مسح الفلاتر", self.clear_filters, "gray")); pl.addLayout(last)
        self.filter_bar = FilterBar(panel)
        self._load_filter_lists()
        refresh_btn = make_button("تحديث", self._reset, "gray"); refresh_btn.setToolTip(REFRESH_TIP)
        self.btn_add = make_button("➕  زيارة جديدة", self.add, "success")
        self.btn_add.setEnabled(security.can("create"))
        self.summary = QLabel(); self.summary.setObjectName("sectionTitle")
        self.body = QVBoxLayout(); self.body.setSpacing(10)
        inner = QWidget(); inner.setObjectName("page"); inner.setLayout(self.body)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(inner)
        top = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("زيارات الشركات للمكان. الزيارة لا تكتمل إلا بتسجيل تقرير نجاحها (مكاتبة أو إشارة صادرة) وربطه بها.")
        sub.setObjectName("pageSub")
        titles.addWidget(page_title("الزيارات")); titles.addWidget(sub)
        top.addLayout(titles); top.addStretch(); top.addWidget(self.filter_bar.button); top.addWidget(refresh_btn); top.addWidget(self.btn_add)
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 12, 18, 12); layout.setSpacing(10)
        layout.addLayout(top); layout.addWidget(self.search_box); layout.addWidget(self.segments); layout.addWidget(self.filter_bar.card)
        layout.addWidget(self.summary); layout.addWidget(self.scroll, 1)
        self.visits: list[dict] = []
        self.focus_id: int | None = None          # زيارة يُراد إبرازها (عند الوصول من إشعار أو مركز المتابعة)
        self._cards: dict[int, QFrame] = {}

    def _load_filter_lists(self) -> None:
        current = {c: c.currentData() for c in (self.f_company, self.f_type, self.f_person, self.f_branch, self.f_dept)}
        for combo, first, kind in ((self.f_company, "كل الشركات", "company"), (self.f_type, "كل التوصيفات", "visit_type"),
                                   (self.f_person, "كل الأشخاص", "person"), (self.f_branch, "كل الأفرع", "branch"),
                                   (self.f_dept, "كل الأقسام", "department")):
            combo.blockSignals(True); combo.clear(); combo.addItem(first, None)
            for o in sv.lookup_list(kind, active_only=False):
                combo.addItem(getattr(o, "label", o.name) + ("" if o.is_active else " (معطّل)"), o.id)
            idx = combo.findData(current[combo])
            combo.setCurrentIndex(idx if idx >= 0 else 0); combo.blockSignals(False)

    def filters(self) -> dict:
        a, b = self.f_dates.values()
        return {"company_id": self.f_company.currentData(), "visit_type_id": self.f_type.currentData(),
                "responsible_id": self.f_person.currentData(), "branch_id": self.f_branch.currentData(), "department_id": self.f_dept.currentData(),
                "scope": self.f_scope.currentData(), "report": self.f_report.currentData(), "date_from": a, "date_to": b}

    def clear_filters(self, emit: bool = True) -> None:
        for c in (self.f_company, self.f_type, self.f_person, self.f_branch, self.f_dept, self.f_scope, self.f_report):
            c.blockSignals(True); c.setCurrentIndex(0); c.blockSignals(False)
        self.f_dates.clear()
        self.search_box.blockSignals(True); self.search_box.clear(); self.search_box.blockSignals(False)   # المرحلة 6: يمسح نص البحث أيضًا
        self._search_timer.stop()
        if emit:
            self._reset()

    def show_segment(self, key: str) -> None:
        """يفتح التبويب المطلوب (للوصول من مؤشرات لوحة المعلومات)."""
        self.clear_filters(emit=False)
        self.search_box.blockSignals(True); self.search_box.clear(); self.search_box.blockSignals(False)
        self.segments.set_value(key, emit=False)
        self.limit = self.PAGE
        self.refresh()

    def show_visit(self, visit_id: int) -> None:
        """يعرض الكل ويُبرز بطاقة زيارة معيّنة (للوصول من الإشعارات)."""
        self.clear_filters(emit=False)
        self.search_box.blockSignals(True); self.search_box.clear(); self.search_box.blockSignals(False)
        self.segments.set_value("all", emit=False)
        self.focus_id = visit_id
        self.refresh()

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

    @staticmethod
    def _bucket(v: dict) -> str:
        return {vs.UPCOMING: "upcoming", vs.TODAY: "upcoming", vs.ONGOING: "ongoing",
                vs.NEEDS_REPORT: "needs_report", vs.COMPLETED: "completed"}[v["state"]["key"]]

    @safe
    def refresh(self) -> None:
        self._load_filter_lists()
        flt = self.filters()
        self.filter_bar.set_active(sum(1 for v in flt.values() if v))
        self.visits = sorted(vs.filter_visits(vs.list_visits(self.search_box.text(), scoped=True), **flt), key=sort_key)
        counts = {"all": len(self.visits)}
        for key in ("upcoming", "ongoing", "needs_report", "completed"):
            counts[key] = sum(1 for v in self.visits if self._bucket(v) == key)
        counts["followup"] = sum(1 for v in self.visits if vs.needs_followup(v))
        self.segments.set_counts(counts)
        seg = self.segments.value()
        shown = [v for v in self.visits if seg == "all" or (vs.needs_followup(v) if seg == "followup" else self._bucket(v) == seg)]
        self._clear()
        self._cards = {}
        if self.focus_id is not None:
            ids = [v["id"] for v in shown]
            if self.focus_id in ids:
                self.limit = max(self.limit, ids.index(self.focus_id) + 1)
        self.summary.setText(f"{len(shown)} زيارة" if shown else "")
        if not shown:
            empty = QLabel("لا توجد زيارات مطابقة."); empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 18px; color: #64748b; padding: 60px;")
            self.body.addWidget(empty)
        for v in shown[:self.limit]:
            self.body.addWidget(self._card(v))
        if len(shown) > self.limit:
            self.body.addWidget(make_button(f"عرض المزيد ({len(shown) - self.limit})", self._more, "gray"))
        self.body.addStretch(1)
        card = self._cards.get(self.focus_id) if self.focus_id is not None else None
        self.focus_id = None
        if card is not None:
            QTimer.singleShot(60, card, lambda c=card: self.scroll.ensureWidgetVisible(c, 0, 40))

    # ---------------------------------------------------------------- البطاقة
    def _card(self, v: dict) -> QFrame:
        color = STATE_COLORS[v["state"]["key"]]
        card = QFrame(); card.setObjectName("pcard")
        self._cards[v["id"]] = card
        border = "3px solid #1d4ed8" if v["id"] == self.focus_id else "1px solid #e2e8f0"
        card.setStyleSheet(f"QFrame#pcard {{ background: white; border: {border}; border-right: 6px solid {color}; border-radius: 12px; }}")
        lay = QVBoxLayout(card); lay.setContentsMargins(16, 12, 16, 12); lay.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(10)
        title = QLabel(f"🏢  {v['company']}"); title.setStyleSheet("font-size: 16px; font-weight: bold; color: #0f172a;")
        badge = QLabel(v["state"]["label"])
        badge.setStyleSheet(f"background: {color}; color: white; border-radius: 9px; padding: 2px 10px; font-weight: bold;")
        when = QLabel(time_text(v)); when.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 14px;")
        head.addWidget(title); head.addWidget(badge); head.addWidget(when); head.addStretch()
        lay.addLayout(head)
        period = fmt(v["start_date"]) + ("" if v["end_date"] == v["start_date"] else f"  ←  {fmt(v['end_date'])}")
        lines = [f"الموضوع: {v['subject']}", f"الفترة: {period}" + (f"   |   التوصيف: {v['visit_type']}" if v["visit_type"] else ""),
                 f"النطاق: {v['scope'] or '—'}" + (f"   |   المسؤول: {v['responsible']}" if v["responsible"] else ""),
                 f"تقرير النجاح: {'تم تسجيله' if v['has_report'] else 'لم يُسجَّل'}   |   مسؤول التقرير: {v['report_owner_text']}"]
        for text in lines:
            lab = QLabel(text); lab.setWordWrap(True); lab.setStyleSheet("font-size: 14px;")
            lay.addWidget(lab)
        if v["notes"]:
            note = QLabel(f"ملاحظات: {v['notes']}"); note.setObjectName("pageSub"); note.setWordWrap(True)
            lay.addWidget(note)
        if v["state"]["key"] == vs.NEEDS_REPORT:
            warn = QLabel("⚠ لم يُسجَّل تقرير نجاح الزيارة بعد — مسؤول التقرير: " + v["report_owner_text"]
                          + (f" — المسؤول: {v['responsible']}" if v["responsible"] else "") + (f" — {v['scope']}" if v["scope"] else ""))
            warn.setStyleSheet("color: #c62828; font-weight: bold;"); warn.setWordWrap(True)
            lay.addWidget(warn)
        lay.addWidget(self._records_box(v))
        foot = QHBoxLayout(); foot.setSpacing(8)
        can_edit = security.can("edit")
        link_btn = make_button("🔗  ربط مكاتبة / إشارة", lambda _c=False, vv=v: self._link_menu(vv, link_btn), "gray")
        link_btn.setEnabled(can_edit)
        edit_btn = make_button("✏ تعديل", lambda _c=False, vv=v: self.edit(vv["id"]), "gray"); edit_btn.setEnabled(can_edit)
        foot.addWidget(link_btn); foot.addWidget(edit_btn)
        if security.can("delete"):
            foot.addWidget(make_button("🗑 حذف", lambda _c=False, vv=v: self.delete(vv), "danger"))
        foot.addStretch()
        lay.addLayout(foot)
        return card

    def _records_box(self, v: dict) -> QFrame:
        box = QFrame(); box.setStyleSheet("QFrame { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }")
        lay = QVBoxLayout(box); lay.setContentsMargins(10, 8, 10, 8); lay.setSpacing(6)
        head = QLabel(f"المكاتبات والإشارات المرتبطة ({len(v['records'])})")
        head.setStyleSheet("font-weight: bold; border: none; background: transparent;")
        lay.addWidget(head)
        if not v["records"]:
            empty = QLabel("لا توجد سجلات مرتبطة بهذه الزيارة بعد."); empty.setObjectName("pageSub")
            empty.setStyleSheet("border: none; background: transparent;")
            lay.addWidget(empty)
        for r in v["records"]:
            row = QHBoxLayout(); row.setSpacing(8)
            is_report = vs.ROLE_REPORT in r["roles"]
            tag = f"{KIND_NAMES[r['kind']]} {r['type']}" + ("  🏁 تقرير نجاح الزيارة" if is_report else "")
            text = QLabel(f"{tag}  —  رقم {r['number']}: {r['title']}  ({fmt(r['date'])})")
            text.setStyleSheet(f"border: none; background: transparent; {'color: #15803d; font-weight: bold;' if is_report else ''}")
            text.setWordWrap(True)
            row.addWidget(text, 1)
            row.addWidget(make_button("📎 فتح المرفق", lambda _c=False, rr=r: self.open_file(rr), "gray"))
            unlink = make_button("✖ فك الربط", lambda _c=False, vv=v, rr=r: self.unlink(vv, rr), "gray")
            unlink.setEnabled(security.can("edit"))
            row.addWidget(unlink)
            lay.addLayout(row)
        return box

    # ---------------------------------------------------------------- الإجراءات
    @safe
    def open_file(self, r: dict) -> None:
        open_record_attachments(self.window(), r["record_id"], r["kind"])

    @safe
    def add(self) -> None:
        if VisitDialog(self.window()).exec():
            self.refresh(); self.changed.emit()

    @safe
    def edit(self, visit_id: int) -> None:
        if VisitDialog(self.window(), visit_id).exec():
            self.refresh(); self.changed.emit()

    @safe
    def delete(self, v: dict) -> None:
        if ask(self, f"حذف زيارة «{v['company']}»؟\nالحذف ناعم: تختفي الزيارة فقط ولا يُحذف أي مكاتبة أو إشارة مرتبطة بها."):
            vs.delete_visit(v["id"])
            self.refresh(); self.changed.emit()

    @safe
    def unlink(self, v: dict, r: dict) -> None:
        if ask(self, f"فك ربط {KIND_NAMES[r['kind']]} رقم {r['number']} عن الزيارة؟\nالسجل نفسه لا يُحذف."):
            for role in r["roles"]:
                vs.unlink_record(v["id"], r["kind"], r["record_id"], role)
            self.refresh(); self.changed.emit()

    def _link_menu(self, v: dict, anchor) -> None:
        menu = QMenu(self)
        for kind in ("correspondence", "signal"):
            for ctype in ("وارد", "صادر"):
                menu.addAction(f"{KIND_NAMES[kind]} {ctype}", lambda k=kind, t=ctype: self.link(v, k, t, vs.ROLE_RELATED))
        menu.addSeparator()
        for kind in ("correspondence", "signal"):
            menu.addAction(f"🏁 تقرير نجاح الزيارة ({KIND_NAMES[kind]} صادرة)",
                           lambda k=kind: self.link(v, k, "صادر", vs.ROLE_REPORT))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    @safe
    def link(self, v: dict, kind: str, ctype: str, role: str) -> None:
        already = [r["record_id"] for r in v["records"] if r["kind"] == kind and role in r["roles"]]
        dlg = SelectRecordDialog(self.window(), kind, ctype, exclude_ids=already)
        if not dlg.exec():
            return
        errors = []
        for rid in dlg.selected_ids:
            try:
                vs.link_record(v["id"], kind, rid, role)
            except security.AppError as exc:
                errors.append(str(exc))
        if errors:
            info(self, "\n".join(dict.fromkeys(errors)))
        self.refresh(); self.changed.emit()
