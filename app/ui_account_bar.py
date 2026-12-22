"""شريط بيانات الحساب في أعلى النافذة (واجهة فقط): حبوب (Pills): الحساب، الشخص، الفرع، والأعمال الإضافية كاملة (Chips) تلتف لسطر آخر عند ضيق العرض.
يقرأ ما تعطيه viewscope.account_info دون أي منطق ربط أو صلاحيات. النصوص الطويلة تُقتطع بـ«…» مع تلميح بالنص الكامل فلا يتداخل شيء ولا يزيد الارتفاع."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

PILL_HEIGHT = 32
COMPACT_BELOW = 780                                  # عرض الصف الأقل منه: تُخفى العناوين الداخلية ويُختصر الدور (تبقى في التلميحات)
SHORT_ROLE = {"admin": "مدير", "editor": "محرر", "viewer": "مشاهد"}
MUTED = "#94a3b8"


class ElideLabel(QLabel):
    """نص في سطر واحد يُقتطع بـ«…» حين يضيق المكان، ويحتفظ بالنص الكامل (text/tooltip)."""

    def __init__(self, text: str = "", style: str = ""):
        super().__init__(text)
        self.setStyleSheet(style)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setToolTip(text)

    def setText(self, text: str) -> None:              # noqa: N802
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:                # noqa: N802
        return QSize(24, super().minimumSizeHint().height())

    def paintEvent(self, _event) -> None:              # noqa: N802
        painter = QPainter(self)
        rect = self.contentsRect()
        shown = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        self.style().drawItemText(painter, rect, int(self.alignment()), self.palette(), self.isEnabled(), shown, QPalette.ColorRole.WindowText)


def _pill(name: str, bg: str, border: str, min_width: int) -> QFrame:
    pill = QFrame(); pill.setObjectName(name)
    pill.setStyleSheet(f"QFrame#{name} {{ background: {bg}; border: 1px solid {border}; border-radius: 12px; }}")
    pill.setFixedHeight(PILL_HEIGHT)
    pill.setMinimumWidth(min_width)
    return pill


class AccountCard(QFrame):
    """حبة الحساب (الأبرز: خلفية نيلية فاتحة): 👤 اسم الحساب (اسم المستخدم) • الدور."""

    def __init__(self):
        super().__init__()
        self.setObjectName("accountCard")
        self.setStyleSheet("QFrame#accountCard { background: #eef2ff; border: 1px solid #c7d2fe; border-radius: 10px; }")
        self.setFixedHeight(PILL_HEIGHT)
        self.setMinimumWidth(145)
        icon = QLabel("👤"); icon.setStyleSheet("background: transparent; border: none; font-size: 14px;")
        self.name = ElideLabel("", "color: #14284b; font-size: 13px; font-weight: bold; background: transparent; border: none;")
        self.role = QLabel()
        self.role.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)          # الدور لا يُقص؛ الاسم هو الذي يُقتطع
        self.role.setStyleSheet("color: #475569; font-size: 12px; background: transparent; border: none;")
        lay = QHBoxLayout(self); lay.setContentsMargins(10, 0, 10, 0); lay.setSpacing(6)
        lay.addWidget(icon); lay.addWidget(self.name, 1); lay.addWidget(self.role)

    def set_account(self, name: str, username: str, role_key: str, role_label: str) -> None:
        self.name.setText(f"{name} ({username})")
        self.role_key, self.role_label = role_key, role_label
        self.role.setToolTip(role_label)
        self.set_compact(getattr(self, "compact", False))

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        label = SHORT_ROLE.get(getattr(self, "role_key", ""), getattr(self, "role_label", "")) if compact else getattr(self, "role_label", "")
        self.role.setText(f"•  {label}")


class InfoCard(QFrame):
    """حبة صغيرة: «عنوان: قيمة» بسطر واحد؛ القيمة الناقصة (غير مرتبط) تظهر خافتة."""

    def __init__(self, name: str, caption: str, bg: str, border: str, value_color: str, min_width: int):
        super().__init__()
        self.setObjectName(name)
        self.setStyleSheet(f"QFrame#{name} {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}")
        self.setFixedHeight(PILL_HEIGHT)
        self.setMinimumWidth(min_width)
        self.value_color = value_color
        self.caption = QLabel(caption); self.caption.setStyleSheet("color: #64748b; font-size: 11px; background: transparent; border: none;")
        self.caption.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.value = ElideLabel("", "font-size: 13px; font-weight: bold; background: transparent; border: none;")
        lay = QHBoxLayout(self); lay.setContentsMargins(10, 0, 10, 0); lay.setSpacing(5)
        lay.addWidget(self.caption); lay.addWidget(self.value, 1)

    def set_value(self, text: str, muted: bool = False, tooltip: str = "") -> None:
        self.value.setText(text)
        color = MUTED if muted else self.value_color
        self.value.setStyleSheet(f"font-size: 13px; font-weight: bold; background: transparent; border: none; color: {color};")
        self.value.setToolTip(tooltip or text)


class ChipsCard(QFrame):
    """الأعمال الإضافية: «العمل الإضافي:» ثم كل الأعمال كاملة (Chips) دون اختصار «+N» ودون الاعتماد على Tooltip. لو ضاق العرض تلتف الأعمال إلى سطر آخر
    منظم داخل نفس البطاقة (FlowLayout)، فيزيد ارتفاع البطاقة بقدر الحاجة فقط."""

    CHIP = "background: #e0e7ff; color: #1e3a8a; border: 1px solid #c7d2fe; border-radius: 8px; padding: 0 8px; font-size: 11px; font-weight: bold;"
    CHIP_H = 22

    def __init__(self):
        super().__init__()
        self.setObjectName("positionsCard")
        self.setStyleSheet("QFrame#positionsCard { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; }")
        self.setMinimumHeight(PILL_HEIGHT)
        self.setMinimumWidth(100)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.caption = QLabel("العمل الإضافي:"); self.caption.setStyleSheet("color: #64748b; font-size: 11px; background: transparent; border: none;")
        from .ui import FlowLayout
        self.flow = FlowLayout(self, 0, 5, 4)
        self.flow.setContentsMargins(10, 4, 10, 4)
        self.names: list[str] = []
        self.chips: list[QLabel] = []

    def set_positions(self, names: list[str]) -> None:
        self.names = list(names)
        self.setToolTip("، ".join(names) if names else "")
        while self.flow.count():
            item = self.flow.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not self.caption:
                widget.deleteLater()
        self.chips = []
        self.flow.addWidget(self.caption)
        if not self.names:
            self._add("لا يوجد", f"color: {MUTED}; font-size: 13px; font-weight: bold; background: transparent; border: none;")
        else:
            for n in self.names:
                self._add(n, self.CHIP)
        self.updateGeometry()

    def _add(self, text: str, css: str) -> None:
        chip = QLabel(text); chip.setStyleSheet(css)
        chip.setFixedHeight(self.CHIP_H)
        chip.setToolTip(text)
        chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.chips.append(chip)
        self.flow.addWidget(chip)

    def needed_width(self) -> int:
        """العرض اللازم لعرض كل الأعمال في سطر واحد (لتقرير وضعها بجانب بقية الحبوب أو في سطر مستقل)."""
        fm = self.fontMetrics()
        total = 24 + self.caption.sizeHint().width()
        for chip in self.chips:
            total += 5 + max(chip.sizeHint().width(), fm.horizontalAdvance(chip.text()) + 22)
        return total


class AccountStrip(QWidget):
    """الحساب ← الشخص ← الفرع ← الأعمال الإضافية (من اليمين لليسار). الأعمال الإضافية تظهر كلها كاملة: بجانب بقية الحبوب لو اتسع العرض،
    وإلا في سطر مستقل أسفلها تلتف فيه الأعمال بشكل منظم. (ثم زر تنبيه الارتباط والإشعارات يضيفهما صاحب النافذة.)"""

    MIN_OTHERS = 520                                 # أقل عرض مريح لحبوب الحساب والشخص والفرع حتى توضع الأعمال الإضافية بجانبها

    def __init__(self):
        super().__init__()
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.account = AccountCard()
        self.person = InfoCard("personCard", "الحساب يخص:", "#f8fafc", "#e2e8f0", "#0f172a", 80)
        self.branch = InfoCard("branchCard", "الفرع:", "#f8fafc", "#e2e8f0", "#0f172a", 56)
        self.positions = ChipsCard()
        self.row1 = QHBoxLayout(); self.row1.setContentsMargins(0, 0, 0, 0); self.row1.setSpacing(6)
        self.row2 = QHBoxLayout(); self.row2.setContentsMargins(0, 0, 0, 0); self.row2.setSpacing(6)
        for widget, stretch in ((self.account, 4), (self.person, 4), (self.branch, 2)):
            self.row1.addWidget(widget, stretch)
        self.layout_ = QVBoxLayout(self); self.layout_.setContentsMargins(0, 0, 0, 0); self.layout_.setSpacing(0)
        self.layout_.addLayout(self.row1); self.layout_.addLayout(self.row2)
        self._inline: bool | None = None
        self._place(False)

    def _place(self, inline: bool) -> None:
        if inline == self._inline:
            return
        self._inline = inline
        self.row1.removeWidget(self.positions); self.row2.removeWidget(self.positions)
        if inline:
            self.row1.addWidget(self.positions, 5)
            self.row2.setContentsMargins(0, 0, 0, 0)
        else:
            self.row2.addWidget(self.positions, 1)
            self.row2.setContentsMargins(0, 4, 0, 0)
        self.positions.updateGeometry(); self.updateGeometry()

    def _reflow(self) -> None:
        need = self.positions.needed_width()
        self.positions.setMinimumWidth(need if self._inline else 100)
        self._place(self.width() - need - 24 >= self.MIN_OTHERS and self.width() > 0)
        self.positions.setMinimumWidth(need if self._inline else 100)

    def update_from(self, info: dict, role_label: str, tooltip: str = "") -> None:
        none = "غير مرتبط"
        self.account.set_account(info.get("full_name") or info["username"], info["username"], info.get("role", ""), role_label)
        self.person.set_value(info.get("person") or none, muted=not info.get("person"))
        self.branch.set_value(info.get("branch") or none, muted=not info.get("branch"))
        self.positions.set_positions(list(info.get("positions") or []))
        self.account.setToolTip(tooltip)
        self.person.setToolTip(f"الحساب يخص: {info.get('person') or none}")
        self.branch.setToolTip(f"الفرع: {info.get('branch') or none}")
        self._reflow()

    def resizeEvent(self, event) -> None:              # noqa: N802
        super().resizeEvent(event)
        compact = self.width() < COMPACT_BELOW
        if compact != getattr(self, "_compact", None):
            self._compact = compact
            for card in (self.person, self.branch):
                card.caption.setVisible(not compact)
            self.account.set_compact(compact)
        self._reflow()

    def all_text(self) -> str:
        """كل النصوص الكاملة المعروضة (للاختبار والتلميحات)."""
        parts = [self.account.name.text(), self.account.role.text(), self.person.value.text(), self.branch.value.text()] + list(self.positions.names)
        return " | ".join(parts)
