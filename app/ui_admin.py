"""شاشات الدخول وإدارة المستخدمين وسجل العمليات."""
from __future__ import annotations

import json

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import reports, security, ui_table
from . import services as sv
from .ui import (BRAND_SHIP, BRAND_TITLE, COPYRIGHT, DEVELOPER, RESOURCES, DateRangeFilter, app_icon, ask, brand_header, color_item, logo_label,
                 info, load_column_widths, make_button, make_card, page_title, rich_tip, safe, save_column_widths)

ENTITY_LABELS = {"correspondence": "مكاتبة", "signal": "إشارة", "visit": "زيارة", "voyage": "طلعة إبحار"}

ACTION_LABELS = {
    "login": "تسجيل دخول", "login_failed": "محاولة دخول فاشلة", "logout": "تسجيل خروج",
    "first_admin": "إنشاء حساب المدير الأول", "user_create": "إضافة مستخدم", "user_role": "تغيير دور مستخدم",
    "user_active": "تفعيل/تعطيل مستخدم", "commander_set": "تعيين/إلغاء القائد", "fixed_targets_set": "تعديل المستلمين الثابتين في التوزيعات", "list_order": "ترتيب قائمة يدويًا", "list_delete": "حذف عنصر من قائمة", "password_reset": "إعادة تعيين كلمة مرور",
    "password_change": "تغيير كلمة المرور", "create": "إضافة سجل", "update": "تعديل سجل",
    "delete": "حذف سجل", "export": "تصدير Excel", "backup": "نسخة احتياطية", "restore": "استعادة نسخة",
    "list_add": "إضافة إلى قائمة", "list_update": "تعديل عنصر قائمة", "list_active": "تفعيل/تعطيل عنصر قائمة",
    "link_add": "ربط وارد بصادر", "link_remove": "فصل ربط وارد/صادر",
    "attachment_add": "إضافة مرفق", "attachment_update": "تعديل مرفق", "attachment_remove": "حذف مرفق",
    "present_assign": "إسناد عرض", "present_complete": "اعتماد إنجاز العرض",
    "present_reopen": "إعادة فتح مهمة عرض", "present_remove": "إزالة إسناد عرض",
    "present_deadline": "تحديد موعد مهمة", "response_assign": "تحديد مسؤول عن الرد",
    "response_complete": "تعليم «تم الرد»", "response_reopen": "إعادة فتح الرد",
    "response_remove": "إزالة مسؤول عن الرد",
    "seen": "تعليم Seen by CO", "unseen": "إلغاء Seen by CO", "backup_export": "نسخة احتياطية كاملة (zip)",
    "position_holders_set": "تعديل المصرّح لهم بعمل إضافي", "distribution_confirm": "تأكيد اطلاع على توزيعة إلكترونية", "user_link": "تعديل ربط حساب بفرد/فرع", "user_update": "تعديل بيانات مستخدم", "voyage_member_add": "إضافة فرد إلى طلعة", "voyage_member_remove": "إزالة فرد من طلعة",
    "voyage_members_set": "تعديل المشاركين في طلعة", "voyage_link": "ربط سجل بطلعة", "voyage_unlink": "فك ربط سجل عن طلعة", "voyage_report_set": "تعيين تقرير نجاح طلعة",
    "voyage_report_change": "تغيير تقرير نجاح طلعة", "voyage_report_clear": "إزالة تقرير نجاح طلعة",
    "voyage_crew_set": "إضافة كشف طاقم لطلعة", "voyage_crew_change": "تغيير رابط كشف الطاقم", "voyage_crew_clear": "حذف رابط كشف الطاقم",
    "voyage_soon": "تنبيه: طلعة قريبة", "voyage_needs_completion": "تنبيه: طلعة تحتاج استكمال",
    "voyage_add": "إضافة طلعة إبحار", "voyage_update": "تعديل طلعة إبحار", "voyage_delete": "حذف طلعة إبحار (ناعم)",
    "visit_add": "إضافة زيارة", "visit_update": "تعديل زيارة", "visit_delete": "حذف زيارة (ناعم)",
    "visit_link": "ربط سجل بزيارة", "visit_unlink": "فك ربط سجل عن زيارة",
    "visit_soon": "تنبيه: زيارة قريبة", "visit_today": "تنبيه: موعد زيارة", "visit_needs_report": "تنبيه: زيارة تحتاج تقريرًا",
}


def format_details(raw: str) -> str:
    """يحوّل تفاصيل العملية (JSON) إلى نص مقروء: «الحقل: من ← إلى»."""
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    parts = []
    for key, value in data.items():
        if isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values()):
            parts += [f"{k}: {v.get('من', '')} ← {v.get('إلى', '')}" for k, v in value.items()] or []
        elif isinstance(value, dict):
            parts.append(f"{key}: {value}")
        elif value not in ("", None, {}):
            parts.append(f"{key}: {value}")
    return " | ".join(parts)


def _label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("fieldLabel")
    return lab


def _password_edit() -> QLineEdit:
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.EchoMode.Password)
    return edit


def _error_label() -> QLabel:
    lab = QLabel()
    lab.setObjectName("warn")
    lab.setWordWrap(True)
    return lab


class BackgroundDialog(QDialog):
    """نافذة بخلفية صورة المركب (app/resources/login_bg.jpg) مع تعتيم خفيف، وكارت شفاف على الجانب
    فيبقى المركب ظاهرًا. لتغيير الخلفية استبدل الصورة."""
    SHIP_X = 0.507          # موضع المركب أفقيًا في الصورة الأصلية (نسبة من العرض)

    def __init__(self, width: int = 1000, height: int = 620):
        super().__init__()
        self.setWindowIcon(app_icon())
        from PySide6.QtWidgets import QApplication
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        w = min(width, avail.width() - 32) if avail else width
        h = min(height, avail.height() - 56) if avail else height
        self.setMinimumSize(min(520, w), min(440, h))
        self.resize(w, h)
        path = RESOURCES / "login_bg.jpg"
        self._bg = QPixmap(str(path)) if path.exists() else QPixmap()
        self._logo = logo_label(110)                             # الشعار أعلى يسار شاشة البداية (يتكيف مع عرض النافذة)
        if self._logo:
            self._logo.setParent(self); self._logo.move(22, 16)
        self._fade_done = False

    def showEvent(self, event) -> None:        # noqa: N802
        super().showEvent(event)
        if not self._fade_done:
            self._fade_done = True
            self.setWindowOpacity(0.0)
            anim = QPropertyAnimation(self, b"windowOpacity", self)
            anim.setDuration(240)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.start()
            self._fade_anim = anim

    def resizeEvent(self, event) -> None:      # noqa: N802
        super().resizeEvent(event)
        if self._logo:
            # إخفاء الشعار مؤقتًا فقط لو ضاق العرض جدًا حتى لا يتداخل مع بطاقة الدخول
            self._logo.setVisible(self.width() >= 760)
            self._logo.move(20, 14)

    def paintEvent(self, _event) -> None:      # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        if self._bg.isNull():
            p.fillRect(self.rect(), QColor("#14284b"))
            return
        # الصورة تغطي النافذة كلها، والمركب في المنتصف ومثبّت من الأسفل فيظهر هيكله ومقدمته تحت الكارت
        scale = max(w / self._bg.width(), h / self._bg.height())
        sw, sh = self._bg.width() * scale, self._bg.height() * scale
        x = min(0.0, max(w - sw, w / 2 - self.SHIP_X * sw))
        y = h - sh
        p.drawPixmap(QRectF(x, y, sw, sh), self._bg, QRectF(self._bg.rect()))
        shade = QLinearGradient(0, 0, 0, h)           # إضاءة خفيفة جدًا تحافظ على وضوح صورة المركب
        shade.setColorAt(0, QColor(248, 250, 252, 26)); shade.setColorAt(1, QColor(15, 23, 42, 10))
        p.fillRect(self.rect(), shade)

    def make_card(self, width: int = 430) -> tuple[QFrame, QVBoxLayout]:
        """كارت فاتح شفاف وخفيف داخل منطقة تمرير معزولة بالـ objectName (تبقى صورة المركب واضحة والنصوص سهلة القراءة)."""
        from PySide6.QtWidgets import QScrollArea, QSizePolicy
        card = QFrame(); card.setObjectName("loginCard")
        card.setMinimumWidth(min(340, width))
        card.setMaximumWidth(width)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.setStyleSheet(
            "QFrame#loginCard { background: rgba(255, 255, 255, 212); border-radius: 20px; "
            "border: 1.5px solid rgba(255, 255, 255, 240); }"
            "QFrame#loginCard QLabel { color: #334155; background: transparent; }"
            "QFrame#loginCard QLabel#fieldLabel { color: #1e293b; font-size: 13px; font-weight: bold; }"
            "QFrame#loginCard QLabel#warn { color: #dc2626; font-weight: bold; }"
            "QFrame#loginCard QLineEdit { background: rgba(255, 255, 255, 245); color: #0f172a; border: 1.5px solid #cbd5e1; "
            "border-radius: 8px; padding: 6px 10px; min-height: 22px; }"
            "QFrame#loginCard QLineEdit:focus { border: 2px solid #2563eb; background: #ffffff; }"
            "QFrame#loginCard QPushButton { background: #1d4ed8; color: #ffffff; border: none; border-radius: 9px; padding: 8px 16px; font-weight: bold; }"
            "QFrame#loginCard QPushButton#success { background: #15803d; color: #ffffff; }"
            "QFrame#loginCard QPushButton#success:hover { background: #166534; }"
            "QFrame#loginCard QPushButton#orange { background: #d97706; color: #ffffff; }"
            "QFrame#loginCard QPushButton#orange:hover { background: #b45309; }"
            "QFrame#loginCard QPushButton#gray { background: rgba(241, 245, 249, 235); color: #1e293b; border: 1px solid #cbd5e1; }"
            "QFrame#loginCard QPushButton#gray:hover { background: #e2e8f0; }"
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28); shadow.setOffset(0, 6); shadow.setColor(QColor(15, 23, 42, 55))
        card.setGraphicsEffect(shadow)
        lay = QVBoxLayout(card); lay.setContentsMargins(26, 18, 26, 18); lay.setSpacing(10)
        title = QLabel(BRAND_TITLE); title.setAlignment(Qt.AlignmentFlag.AlignCenter); title.setWordWrap(True)
        title.setStyleSheet("font-size: 17px; font-weight: bold; color: #14284b; background: transparent;")
        ship = QLabel(BRAND_SHIP); ship.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ship.setStyleSheet("font-size: 22px; font-weight: bold; color: #b45309; background: transparent;")
        line = QFrame(); line.setFixedHeight(2); line.setStyleSheet("background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 transparent, stop:0.2 #d97706, stop:0.8 #d97706, stop:1 transparent); border: none;")
        lay.addWidget(title); lay.addWidget(ship); lay.addWidget(line); lay.addSpacing(2)

        # منطقة تمرير شفافة (معزولة بالمعرّف scrollHost فلا ترث الحقول والأزرار الشفافية أبدًا)
        scroll_host = QWidget(); scroll_host.setObjectName("scrollHost")
        scroll_host.setStyleSheet("QWidget#scrollHost { background: transparent; }")
        sh = QVBoxLayout(scroll_host); sh.setContentsMargins(16, 10, 16, 10); sh.setSpacing(8)
        sh.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        sh.addStretch(1)
        scroll = QScrollArea(); scroll.setObjectName("loginScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea#loginScroll { background: transparent; border: none; }")
        scroll.viewport().setObjectName("loginViewport")
        scroll.viewport().setStyleSheet("QWidget#loginViewport { background: transparent; }")
        scroll.setWidget(scroll_host)

        outer = QVBoxLayout(self); outer.setContentsMargins(16, 12, 16, 12); outer.setSpacing(6)
        outer.addWidget(scroll, 1)
        # التوقيع وحقوق النشر والإصدار أسفل الصورة (فاتح وخفيف)
        footer = QFrame(); footer.setObjectName("loginFooter")
        footer.setStyleSheet(
            "QFrame#loginFooter { background: rgba(255, 255, 255, 195); border: 1px solid rgba(255, 255, 255, 230); border-radius: 12px; } "
            "QFrame#loginFooter QLabel { color: #334155; background: transparent; }"
        )
        fl = QVBoxLayout(footer); fl.setContentsMargins(18, 5, 18, 5); fl.setSpacing(0)
        dev = QLabel(DEVELOPER); dev.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        dev.setAlignment(Qt.AlignmentFlag.AlignCenter); dev.setStyleSheet("font-size: 13px; font-weight: bold; color: #14284b;")
        cr = QLabel(COPYRIGHT); cr.setAlignment(Qt.AlignmentFlag.AlignCenter); cr.setStyleSheet("font-size: 11px; color: #475569;")
        fl.addWidget(dev); fl.addWidget(cr)
        outer.addWidget(footer, 0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        return card, lay

    @staticmethod
    def field(label: str, widget: QWidget) -> QVBoxLayout:
        box = QVBoxLayout(); box.setSpacing(4)
        box.addWidget(_label(label)); box.addWidget(widget)
        return box


class LoginDialog(BackgroundDialog):
    def __init__(self):
        super().__init__(1100, 720)
        self.setWindowTitle(f"تسجيل الدخول — {BRAND_SHIP}")
        self.username = QLineEdit(); self.username.setPlaceholderText("اسم المستخدم"); self.username.setMinimumHeight(40)
        self.password = _password_edit(); self.password.setPlaceholderText("كلمة المرور"); self.password.setMinimumHeight(40)
        self.err = _error_label()
        enter = make_button("دخول", self.try_login, "success"); enter.setMinimumHeight(44)
        enter.setStyleSheet("QPushButton { font-size: 17px; }")
        card, lay = self.make_card(430)
        lay.addLayout(self.field("اسم المستخدم", self.username))
        lay.addSpacing(6)
        lay.addLayout(self.field("كلمة المرور", self.password))
        lay.addWidget(self.err)
        btns = QHBoxLayout()
        btns.addWidget(enter, 3); btns.addWidget(make_button("خروج", self.reject, "gray"), 1)
        lay.addLayout(btns)
        self.username.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.try_login)
        self.username.setFocus()

    @safe
    def try_login(self) -> None:
        ok, message = sv.authenticate(self.username.text(), self.password.text(), enforce_lockout=True)
        if ok:
            self.accept()
            return
        self.err.setText(message)
        self.password.clear()
        self.password.setFocus()


class FirstRunDialog(BackgroundDialog):
    """أول تشغيل: إنشاء حساب المدير."""
    def __init__(self):
        super().__init__(1100, 800)
        self.setWindowTitle(f"إعداد البرنامج لأول مرة — {BRAND_SHIP}")
        self.username = QLineEdit("admin")
        self.full_name = QLineEdit()
        self.password = _password_edit()
        self.confirm = _password_edit()
        self.err = _error_label()
        intro = QLabel("مرحبًا. أنشئ حساب مدير النظام، واحتفظ بكلمة المرور في مكان آمن؛ "
                       "فهي اللازمة لإدارة المستخدمين والنسخ الاحتياطي.")
        intro.setWordWrap(True)
        card, lay = self.make_card(440)
        lay.addWidget(intro)
        for label, w in (("اسم المستخدم", self.username), ("الاسم الكامل", self.full_name),
                         ("كلمة المرور", self.password), ("تأكيد كلمة المرور", self.confirm)):
            lay.addLayout(self.field(label, w))
        lay.addWidget(self.err)
        btn_create = make_button("إنشاء الحساب والدخول", self.create, "success")
        btn_create.setDefault(True)
        lay.addWidget(btn_create)
        lay.addWidget(make_button("لدي نسخة احتياطية قديمة — استعادتها", self.restore_backup, "orange"))
        lay.addWidget(make_button("خروج", self.reject, "gray"))
        self.confirm.returnPressed.connect(self.create)

    @safe
    def restore_backup(self) -> None:
        """بعد إعادة تنزيل البرنامج: استعادة كل البيانات (والمستخدمين) من ملف نسخة احتياطية قديم (ZIP أو CSBAK مشفّرة)، ثم الدخول بحسابك القديم."""
        path, _ = QFileDialog.getOpenFileName(self, "اختر ملف النسخة الاحتياطية", "", "نسخة احتياطية (*.zip *.csbak)")
        if not path:
            return
        pwd = ""
        if sv.is_encrypted_backup_file(path):
            pwd, ok = QInputDialog.getText(self, "نسخة احتياطية مشفّرة",
                                           "أدخل كلمة مرور فك تشفير النسخة الاحتياطية (.csbak):",
                                           QLineEdit.EchoMode.Password)
            if not ok:
                return
        try:
            m = sv.inspect_backup_archive(path, password=pwd)
        except security.AppError as e:
            self.err.setText(str(e))
            return
        rec = m.get("records", {})
        if not ask(self, f"استعادة نسخة بتاريخ {m.get('created_at', '؟')}\n"
                         f"({rec.get('correspondence', 0)} مكاتبة، {rec.get('signals', 0)} إشارة، {rec.get('users', 0)} مستخدم).\n"
                         "ستُستعاد كل البيانات والمرفقات (الروابط) والمستخدمون. هل تريد المتابعة؟"):
            return
        sv.restore_from_archive(path, password=pwd)
        info(self, "تمت استعادة النسخة بنجاح. سجّل الدخول بحسابك القديم.")
        self.done(2)

    @safe
    def create(self) -> None:
        if self.password.text() != self.confirm.text():
            self.err.setText("كلمتا المرور غير متطابقتين.")
            return
        try:
            sv.create_first_admin(self.username.text(), self.full_name.text(), self.password.text())
        except security.AppError as e:
            self.err.setText(str(e))
            return
        ok, message = sv.authenticate(self.username.text(), self.password.text())
        if ok:
            self.accept()
        else:
            self.err.setText(message)


class ChangePasswordDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("تغيير كلمة المرور")
        self.setMinimumWidth(400)
        self.old = _password_edit()
        self.new = _password_edit()
        self.confirm = _password_edit()
        self.err = _error_label()
        form = QFormLayout()
        form.addRow(_label("كلمة المرور الحالية"), self.old)
        form.addRow(_label("كلمة المرور الجديدة"), self.new)
        form.addRow(_label("تأكيد الجديدة"), self.confirm)
        row = QHBoxLayout()
        btn_save = make_button("حفظ", self.save, "success")
        btn_save.setDefault(True)
        row.addWidget(btn_save)
        row.addWidget(make_button("إلغاء", self.reject, "gray"))
        row.addStretch()
        self.confirm.returnPressed.connect(self.save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.err)
        layout.addLayout(row)

    @safe
    def save(self) -> None:
        if self.new.text() != self.confirm.text():
            self.err.setText("كلمتا المرور الجديدتان غير متطابقتين.")
            return
        try:
            sv.change_own_password(self.old.text(), self.new.text())
        except security.AppError as e:
            self.err.setText(str(e))
            return
        info(self, "تم تغيير كلمة المرور.")
        self.accept()


def _link_combos(person_id: int | None = None, branch_id: int | None = None) -> tuple[QComboBox, QComboBox]:
    """قائمتا ربط الحساب: الفرد والفرع. يمكن اختيار أحدهما أو كليهما (اختيار أحدهما لا يمنع الآخر)."""
    person, branch = QComboBox(), QComboBox()
    person.addItem("— بلا ربط —", None)
    for p in sv.lookup_list("person", active_only=False):
        if p.is_active or p.id == person_id:
            person.addItem(p.label + ("" if p.is_active else " (معطّل)"), p.id)
    branch.addItem("— بلا ربط —", None)
    for b in sv.lookup_list("branch", active_only=True):
        branch.addItem(b.name, b.id)
    person.setCurrentIndex(max(person.findData(person_id), 0))
    branch.setCurrentIndex(max(branch.findData(branch_id), 0))
    return person, branch


class LinkDialog(QDialog):
    """ربط حساب بفرد و/أو بفرع أو فك الربط: الفرد = توزيعاته الشخصية وأعماله الإضافية، والفرع = توزيعات الفرع وأقسامه، والاثنان معًا يجمعان النطاقين."""
    def __init__(self, parent, user):
        super().__init__(parent)
        self.setWindowTitle(f"ربط الحساب: {user.username}")
        self.setMinimumWidth(460)
        self.user = user
        self.person, self.branch = _link_combos(user.person_id, user.branch_id)
        self.err = _error_label()
        form = QFormLayout()
        form.addRow(_label("الفرد"), self.person)
        form.addRow(_label("الفرع"), self.branch)
        note = QLabel("اختر فردًا أو فرعًا أو الاثنين معًا (لا يمنع اختيار أحدهما الآخر). الفرد يطّلع على توزيعاته الإلكترونية وأعماله الإضافية الحالية، "
                      "والفرع على توزيعاته الإلكترونية وأقسامه (ولا يؤكد نيابة عن فرد)، والمرتبط بالاثنين يرى النطاقين. الربط لا يمنح صلاحيات إدارية. "
                      "يسري التغيير من تسجيل الدخول التالي.")
        note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(make_button("حفظ", self.save, "success")); row.addWidget(make_button("إلغاء", self.reject, "gray")); row.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(form); layout.addWidget(note); layout.addWidget(self.err); layout.addLayout(row)

    @safe
    def save(self) -> None:
        try:
            sv.set_user_link(self.user.id, self.person.currentData(), self.branch.currentData())
        except security.AppError as e:
            self.err.setText(str(e))
            return
        self.accept()


class EditUserDialog(QDialog):
    """تعديل اسم المستخدم والاسم الكامل (للمدير). لا يغيّر كلمة السر ولا الدور ولا الربط ولا الصلاحيات."""
    def __init__(self, parent, user):
        super().__init__(parent)
        self.setWindowTitle(f"تعديل بيانات المستخدم: {user.username}")
        self.setMinimumWidth(440)
        self.user = user
        self.username = QLineEdit(user.username); self.username.setMaxLength(60)
        self.full_name = QLineEdit(user.full_name); self.full_name.setMaxLength(120)
        self.err = _error_label()
        form = QFormLayout()
        form.addRow(_label("اسم المستخدم"), self.username)
        form.addRow(_label("الاسم الكامل"), self.full_name)
        note = QLabel("اسم المستخدم من 3 إلى 60 حرفًا بدون مسافات وفريد. سجل العمليات يحتفظ بكل ما سبق، ولا تتغير كلمة السر أو الدور أو الصلاحيات.")
        note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(make_button("حفظ", self.save, "success")); row.addWidget(make_button("إلغاء", self.reject, "gray")); row.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(form); layout.addWidget(note); layout.addWidget(self.err); layout.addLayout(row)

    @safe
    def save(self) -> None:
        try:
            sv.update_user(self.user.id, self.username.text(), self.full_name.text())
        except security.AppError as e:
            self.err.setText(str(e))
            return
        self.accept()


class UserDialog(QDialog):
    """إضافة مستخدم جديد (للمدير فقط)."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("إضافة مستخدم")
        self.setMinimumWidth(420)
        self.username = QLineEdit()
        self.full_name = QLineEdit()
        self.role = QComboBox()
        for key, name in security.ROLES.items():
            self.role.addItem(name, key)
        self.role.setCurrentIndex(list(security.ROLES).index("viewer"))
        self.password = _password_edit()
        self.confirm = _password_edit()
        self.err = _error_label()
        self.person, self.branch = _link_combos()
        form = QFormLayout()
        form.addRow(_label("اسم المستخدم"), self.username)
        form.addRow(_label("الاسم الكامل"), self.full_name)
        form.addRow(_label("الدور"), self.role)
        form.addRow(_label("الفرد (اختياري)"), self.person)
        form.addRow(_label("الفرع (اختياري)"), self.branch)
        form.addRow(_label("كلمة المرور"), self.password)
        form.addRow(_label("تأكيد كلمة المرور"), self.confirm)
        row = QHBoxLayout()
        row.addWidget(make_button("إضافة", self.save, "success"))
        row.addWidget(make_button("إلغاء", self.reject, "gray"))
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.err)
        layout.addLayout(row)

    @safe
    def save(self) -> None:
        if self.password.text() != self.confirm.text():
            self.err.setText("كلمتا المرور غير متطابقتين.")
            return
        try:
            sv.create_user(self.username.text(), self.full_name.text(), self.password.text(),
                           self.role.currentData(), self.person.currentData(), self.branch.currentData())
        except security.AppError as e:
            self.err.setText(str(e))
            return
        self.accept()


class UsersPage(QWidget):
    COLS = ["اسم المستخدم", "الاسم الكامل", "الدور", "الربط (فرد/فرع)", "الحالة", "آخر دخول", "القائد"]

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self._table_ctrl = ui_table.configure_table(
            self.table, "users", {0: 130, 1: 180, 2: 100, 3: 180, 4: 90, 5: 145, 6: 90},
            default_sort=(0, False), stretch_last=True,
        )
        actions = QHBoxLayout()
        actions.addWidget(make_button("إضافة مستخدم", self.add_user, "success"))
        actions.addWidget(make_button("تعديل البيانات", self.edit_user))
        actions.addWidget(make_button("تغيير الدور", self.change_role))
        actions.addWidget(make_button("ربط الحساب بفرد/فرع", self.link_account))
        actions.addWidget(make_button("تفعيل / تعطيل", self.toggle_active, "orange"))
        actions.addWidget(make_button("تعيين / إلغاء القائد", self.toggle_commander, "gray"))
        actions.addWidget(make_button("إعادة تعيين كلمة المرور", self.reset_password, "gray"))
        actions.addStretch()
        note = QLabel("المدير: كل الصلاحيات.  المحرر: إضافة وتعديل وتصدير بدون حذف.  المشاهد: عرض وبحث فقط.  "
                      "نطاق رؤية التوزيعات الإلكترونية يعتمد على ربط الحساب بفرد و/أو فرع (والمدير يرى الكل).  "
                      "القائد: حساب واحد فقط (أي دور)، يُسجَّل اطلاعه تلقائيًا عند فتح تفاصيل المكاتبة/الإشارة، ولا يمنحه التعيين صلاحيات إدارية.")
        note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(10)
        layout.addWidget(page_title("المستخدمون"))
        layout.addWidget(note)
        layout.addLayout(actions)
        layout.addWidget(self.table, 1)
        # ---- إعدادات الخط العام للبرنامج (للمدير فقط)
        font_card = make_card()
        fc = QVBoxLayout(font_card); fc.setContentsMargins(16, 12, 16, 12); fc.setSpacing(8)
        fh = QLabel("إعدادات المظهر والخط (للمدير)"); fh.setObjectName("sectionTitle")
        frow = QHBoxLayout(); frow.setSpacing(10)
        self.font_combo = QComboBox()
        for fam, label in sv.APP_FONTS:
            self.font_combo.addItem(label, fam)
        self.font_combo.setMinimumWidth(300)
        self.font_preview = QLabel("معاينة الخط: نظام إدارة ومتابعة المكاتبات والإشارات — CorrespondenceSystem 2026")
        self.font_preview.setWordWrap(True)
        self.font_combo.currentIndexChanged.connect(self._preview_font)
        frow.addWidget(_label("خط البرنامج:"))
        frow.addWidget(self.font_combo)
        frow.addWidget(make_button("✔  حفظ وتطبيق الخط", self.save_font, "success"))
        frow.addStretch(1)
        fc.addWidget(fh); fc.addLayout(frow); fc.addWidget(self.font_preview)
        layout.addWidget(font_card)
        self.users = []
        self._sync_font_ui()

    def _sync_font_ui(self) -> None:
        cur = sv.get_app_font()
        idx = self.font_combo.findData(cur)
        if idx >= 0:
            self.font_combo.setCurrentIndex(idx)
        self._preview_font()

    def _preview_font(self) -> None:
        fam = self.font_combo.currentData() or "Cairo"
        self.font_preview.setStyleSheet(
            f'font-family: "{fam}"; font-size: 14px; font-weight: bold; color: #14284b; '
            f'background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px 12px;'
        )

    @safe
    def save_font(self) -> None:
        fam = self.font_combo.currentData() or "Cairo"
        sv.set_app_font(fam)
        from .ui import apply_app_font
        apply_app_font(None, fam)
        self._preview_font()
        info(self, f"تم حفظ وتطبيق الخط «{fam}» على البرنامج بالكامل بنجاح.")

    def refresh(self) -> None:
        self._sync_font_ui()
        self.users = sv.list_users()
        persons = {p.id: p.label for p in sv.lookup_list("person", active_only=False, pool="all")}
        branches = {b.id: b.name for b in sv.lookup_list("branch", active_only=False)}
        with self._table_ctrl.populating():
            self.table.setRowCount(len(self.users))
            for i, u in enumerate(self.users):
                last = u.last_login.strftime("%d/%m/%Y %H:%M") if u.last_login else "—"
                link = ("فرد: " + persons.get(u.person_id, "؟")) if u.person_id else (("فرع: " + branches.get(u.branch_id, "؟")) if u.branch_id else "—")
                values = [
                    (u.username, ui_table.sort_key_text(u.username)),
                    (u.full_name, ui_table.sort_key_text(u.full_name)),
                    (security.ROLES.get(u.role, u.role), ui_table.sort_key_text(security.ROLES.get(u.role, u.role))),
                    (link, ui_table.sort_key_text(link)),
                    ("مفعّل" if u.is_active else "معطّل", ui_table.sort_key_text("مفعّل" if u.is_active else "معطّل")),
                    (last, ui_table.sort_key_date(u.last_login)),
                    ("✔ القائد" if u.is_commander else "", ui_table.sort_key_num(0 if u.is_commander else 1)),
                ]
                for j, (v, sk) in enumerate(values):
                    item = ui_table.make_item(v, sk, user_data=u.id if j == 0 else None)
                    if j == 4:
                        color_item(item, "#2e7d32" if u.is_active else "#c62828")
                    self.table.setItem(i, j, item)

    def _selected(self):
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            info(self, "اختر مستخدمًا من الجدول أولًا.")
            return None
        first = self.table.item(row, 0)
        uid = first.data(Qt.ItemDataRole.UserRole) if first is not None else None
        user = next((u for u in self.users if u.id == uid), None) if uid is not None else (self.users[row] if row < len(self.users) else None)
        if user is None:
            info(self, "اختر مستخدمًا من الجدول أولًا.")
        return user

    @safe
    def add_user(self) -> None:
        if UserDialog(self.window()).exec():
            self.refresh()

    @safe
    def change_role(self) -> None:
        user = self._selected()
        if not user:
            return
        keys = list(security.ROLES)
        name, ok = QInputDialog.getItem(self, "تغيير الدور", f"الدور الجديد للمستخدم {user.username}:",
                                        list(security.ROLES.values()), keys.index(user.role), False)
        if ok:
            sv.set_user_role(user.id, keys[list(security.ROLES.values()).index(name)])
            self.refresh()

    @safe
    def edit_user(self) -> None:
        user = self._selected()
        if user and EditUserDialog(self.window(), user).exec():
            self.refresh()

    @safe
    def link_account(self) -> None:
        user = self._selected()
        if user and LinkDialog(self.window(), user).exec():
            self.refresh()

    @safe
    def toggle_active(self) -> None:
        user = self._selected()
        if not user:
            return
        action = "تعطيل" if user.is_active else "تفعيل"
        if ask(self, f"هل تريد {action} حساب {user.username}؟"):
            sv.set_user_active(user.id, not user.is_active)
            self.refresh()

    @safe
    def toggle_commander(self) -> None:
        user = self._selected()
        if not user:
            return
        if user.is_commander:
            if ask(self, f"إلغاء تعيين {user.username} كقائد؟ (لن يُسجَّل اطلاع تلقائي لأي حساب حتى تعيّن قائدًا.)"):
                sv.set_commander(None)
                self.refresh()
        elif ask(self, f"تعيين {user.username} قائدًا؟ (حساب واحد فقط: سيُلغى تعيين القائد الحالي إن وُجد، ولا يتغيّر دور أي حساب.)"):
            sv.set_commander(user.id)
            self.refresh()

    @safe
    def reset_password(self) -> None:
        user = self._selected()
        if not user:
            return
        password, ok = QInputDialog.getText(self, "إعادة تعيين كلمة المرور",
                                            f"كلمة المرور الجديدة للمستخدم {user.username}:",
                                            QLineEdit.EchoMode.Password)
        if ok:
            sv.reset_password(user.id, password)
            info(self, "تم تغيير كلمة المرور.")


class AuditPage(QWidget):
    """سجل الأحداث (للمدير): كل ما جرى في البرنامج، مع بحث وفلتر فترة وتصدير إلى Excel."""
    COLS = ["الوقت", "المستخدم", "الحدث", "العنصر", "رقم", "التفاصيل"]

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.rows: list = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self.width_timer = QTimer(self); self.width_timer.setSingleShot(True); self.width_timer.setInterval(400)
        self.width_timer.timeout.connect(self._save_widths)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("ابحث في سجل الأحداث (مستخدم، حدث، رقم مكاتبة...)")
        self.search_box.setMinimumHeight(40)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(lambda _t: self.timer.start())
        self.range = DateRangeFilter("الفترة")
        self.range.changed.connect(self.refresh)
        self.count = QLabel(); self.count.setObjectName("fieldLabel")
        self.btn_verify = make_button("🛡  التحقق من السلامة", self.verify_chain, "gray")
        self.btn_verify.setToolTip("فحص سلسلة التوقيع الرقمي (HMAC) للتأكد من عدم تعديل سجل الأحداث")
        self.btn_export = make_button("تصدير إلى Excel", self.export, "gray")
        self.btn_export.setEnabled(security.can("export"))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True); self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self._table_ctrl = ui_table.configure_table(
            self.table, "audit_log", {0: 155, 1: 115, 2: 190, 3: 110, 4: 75, 5: 560},
            default_sort=(0, True), stretch_last=True,
        )
        card = make_card(); cl = QVBoxLayout(card); cl.setContentsMargins(14, 12, 14, 12); cl.setSpacing(10)
        cl.addWidget(self.search_box); cl.addWidget(self.range)
        top = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(0)
        sub = QLabel("كل العمليات المهمة: من، متى، ماذا (بالقيم قبل وبعد). لا تُسجَّل كلمات المرور."); sub.setObjectName("pageSub")
        titles.addWidget(page_title("سجل الأحداث")); titles.addWidget(sub)
        top.addLayout(titles); top.addStretch(); top.addWidget(self.count); top.addWidget(self.btn_verify); top.addWidget(self.btn_export)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(10)
        layout.addLayout(top); layout.addWidget(card); layout.addWidget(self.table, 1)

    def _save_widths(self) -> None:
        self._table_ctrl.save()

    def hideEvent(self, event) -> None:      # noqa: N802
        self._save_widths()
        super().hideEvent(event)

    def _fetch(self, limit):
        d_from, d_to = self.range.values()
        return sv.list_audit(self.search_box.text(), limit, d_from, d_to)

    @safe
    def refresh(self) -> None:
        rows = self._fetch(1000)
        self.rows = rows
        self.count.setText(f"{len(rows)} حدث" + (" (أحدث 1000)" if len(rows) >= 1000 else ""))
        with self._table_ctrl.populating():
            self.table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                details = format_details(r.details)
                values = [
                    (r.timestamp.strftime("%d/%m/%Y %H:%M:%S"), ui_table.sort_key_date(r.timestamp)),
                    (r.username or "—", ui_table.sort_key_text(r.username or "")),
                    (ACTION_LABELS.get(r.action, r.action), ui_table.sort_key_text(ACTION_LABELS.get(r.action, r.action))),
                    (ENTITY_LABELS.get(r.entity, r.entity), ui_table.sort_key_text(ENTITY_LABELS.get(r.entity, r.entity))),
                    ("" if r.entity_id is None else str(r.entity_id), ui_table.sort_key_num(r.entity_id)),
                    (details[:400], ui_table.sort_key_text(details[:400])),
                ]
                for j, (v, sk) in enumerate(values):
                    item = ui_table.make_item(v, sk)
                    if j == 5 and details:
                        item.setToolTip(rich_tip(details))
                    if j == 2 and r.action == "login_failed":
                        color_item(item, "#c62828")
                    self.table.setItem(i, j, item)

    @safe
    def verify_chain(self) -> None:
        """التحقق من سلامة سلسلة توقيع سجل التدقيق (HMAC)."""
        security.require("view_audit")
        from . import crypto_utils
        res = crypto_utils.verify_audit_chain()
        verified = res.get("verified", 0)
        legacy = res.get("unsigned_legacy", 0)
        tampered = res.get("tampered_ids") or []
        if res.get("ok"):
            msg = f"✔ سجل التدقيق سليم ولم يتعرض لأي تعديل.\nالسجلات الموثّقة بالسلسلة: {verified}"
            if legacy:
                msg += f"\nسجلات قديمة قبل تفعيل السلسلة: {legacy}"
            info(self, msg)
        else:
            QMessageBox.warning(
                self,
                "تحذير أمني — سجل التدقيق",
                f"⚠ تم رصد تعديل أو كسر في سلسلة سلامة سجل التدقيق!\n"
                f"السجلات السليمة: {verified}\n"
                f"أرقام السجلات المتأثرة: {', '.join(str(x) for x in tampered[:20])}",
            )

    @safe
    def export(self) -> None:
        """تصدير كل ما يطابق البحث والفترة (وليس المعروض فقط) إلى Excel."""
        rows = self._fetch(None)
        if not rows:
            info(self, "لا توجد أحداث لتصديرها.")
            return
        path = reports.export_audit(rows, ACTION_LABELS, format_details)
        info(self, f"تم تصدير {len(rows)} حدث بنجاح\n{path}")


class HistoryDialog(QDialog):
    """كل ما جرى على سجل بالترتيب الزمني (للقراءة فقط): الحالة الحالية في الأعلى ثم الأحداث السابقة."""
    COLS = ["الوقت", "المستخدم", "العملية", "التفاصيل"]

    def __init__(self, parent, record_id: int, kind: str = "correspondence"):
        super().__init__(parent)
        self.setWindowTitle(f"سجل تغييرات {sv.KINDS[kind]['one']}")
        self.resize(900, 480)
        rows = sv.record_history(record_id, kind)
        table = QTableWidget(len(rows), len(self.COLS))
        table.setHorizontalHeaderLabels(self.COLS)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for col, width in {0: 140, 1: 100, 2: 190}.items():
            table.setColumnWidth(col, width)
        for i, r in enumerate(rows):
            for j, v in enumerate((r.timestamp.strftime("%d/%m/%Y %H:%M:%S"), r.username or "—",
                                   ACTION_LABELS.get(r.action, r.action), format_details(r.details))):
                item = QTableWidgetItem(v)
                item.setToolTip(v)
                table.setItem(i, j, item)
        row = QHBoxLayout()
        row.addWidget(make_button("إغلاق", self.accept, "gray")); row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(page_title("سجل التغييرات"))
        layout.addWidget(QLabel("لا يمكن تعديل هذا السجل أو حذف أي سطر منه." if rows else "لا توجد عمليات مسجّلة لهذا السجل."))
        layout.addWidget(table, 1); layout.addLayout(row)
