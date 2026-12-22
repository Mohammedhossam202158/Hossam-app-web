"""نافذة تقرير المتابعة: اختيار أنواع المتابعة والفترة والجهة، معاينة، معاينة الطباعة، طباعة، تصدير PDF وWord.
كل الجمع والتحويل في follow_report (الطباعة وPDF بمكونات Qt الموجودة، وWord بملف HTML يفتحه Word: بلا مكتبة إضافية)."""
from __future__ import annotations

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QTextBrowser, QVBoxLayout)

from . import follow_report as fr
from . import security
from .ui import info, make_button, make_date_edit, safe


class FollowReportDialog(QDialog):
    """معاينة تقرير الأعمال المتأخرة وغير المكتملة. الجمع بصلاحية العرض، والتصدير إلى ملف (PDF/Word) بصلاحية التصدير."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("تقرير المتابعة — الأعمال المتأخرة وغير المكتملة")
        self.resize(1100, 720)
        self.data: dict | None = None
        self.type_boxes: dict[str, QCheckBox] = {}
        types_box = QGroupBox("أنواع المتابعة المضمَّنة")
        tl = QVBoxLayout(types_box)
        for key, label in fr.TYPES.items():
            box = QCheckBox(label); box.setChecked(True)
            self.type_boxes[key] = box
            tl.addWidget(box)
        self.use_period = QCheckBox("تحديد فترة (بتاريخ الاستحقاق)")
        self.date_from, self.date_to = make_date_edit(), make_date_edit()
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        self.date_from.setEnabled(False); self.date_to.setEnabled(False)
        self.use_period.toggled.connect(lambda on: (self.date_from.setEnabled(on), self.date_to.setEnabled(on)))
        self.party = QLineEdit(); self.party.setPlaceholderText("جزء من اسم الجهة أو الشخص المعني (اختياري)")
        form = QFormLayout()
        form.addRow(self.use_period)
        form.addRow(QLabel("من"), self.date_from); form.addRow(QLabel("إلى"), self.date_to)
        form.addRow(QLabel("الجهة / الشخص"), self.party)
        self.preview = QTextBrowser()
        self.preview.setOpenLinks(False)
        self.status = QLabel(""); self.status.setObjectName("pageSub")
        side = QVBoxLayout()
        side.addWidget(types_box); side.addLayout(form)
        side.addWidget(make_button("تحديث المعاينة", self.refresh, "success"))
        side.addStretch()
        can_export = security.can("export")
        btn_pdf, btn_word = make_button("📄 تصدير PDF", self.export_pdf, "gray"), make_button("📝 تصدير Word", self.export_word, "gray")
        btn_pdf.setEnabled(can_export); btn_word.setEnabled(can_export)
        bar = QHBoxLayout()
        bar.addWidget(make_button("👁 معاينة الطباعة", self.print_preview, "gray")); bar.addWidget(make_button("🖨 طباعة", self.print_report, "success"))
        bar.addWidget(btn_pdf); bar.addWidget(btn_word); bar.addStretch(); bar.addWidget(self.status); bar.addWidget(make_button("إغلاق", self.accept, "gray"))
        main = QHBoxLayout(); main.addLayout(side); main.addWidget(self.preview, 1)
        layout = QVBoxLayout(self); layout.addLayout(main, 1); layout.addLayout(bar)
        self.refresh()

    def _selected(self) -> set[str]:
        return {k for k, box in self.type_boxes.items() if box.isChecked()}

    @safe
    def refresh(self) -> None:
        selected = self._selected()
        if not selected:
            self.data = None
            self.preview.setHtml("<p dir='rtl'>اختر نوعًا واحدًا على الأقل من أنواع المتابعة.</p>")
            self.status.setText("")
            return
        d_from = self.date_from.date().toPython() if self.use_period.isChecked() else None
        d_to = self.date_to.date().toPython() if self.use_period.isChecked() else None
        self.data = fr.collect(selected, d_from, d_to, self.party.text())
        self.preview.setHtml(fr.build_html(self.data["grouped"], self.data["meta"]))
        total = sum(fr.summary(self.data["grouped"]).values())
        self.status.setText(f"{total} سجل")

    def _ready(self) -> bool:
        if self.data is None or not sum(fr.summary(self.data["grouped"]).values()):
            info(self, "لا توجد أعمال لعرضها أو طباعتها بهذا الاختيار.")
            return False
        return True

    def _document(self) -> QTextDocument:
        doc = QTextDocument()
        from . import services as sv
        doc.setDefaultFont(QFont(sv.get_app_font(), 10))
        option = doc.defaultTextOption()
        option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        doc.setDefaultTextOption(option)
        doc.setHtml(fr.build_html(self.data["grouped"], self.data["meta"]))
        return doc

    @staticmethod
    def _printer(pdf_path: str | None = None):
        from PySide6.QtGui import QPageLayout
        from PySide6.QtPrintSupport import QPrinter
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageOrientation(QPageLayout.Orientation.Landscape)           # الجدول عريض: الطباعة أفقية
        if pdf_path:
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(pdf_path)
        return printer

    @safe
    def print_preview(self) -> None:
        if not self._ready():
            return
        from PySide6.QtPrintSupport import QPrintPreviewDialog
        doc, printer = self._document(), self._printer()
        dlg = QPrintPreviewDialog(printer, self)
        dlg.paintRequested.connect(lambda p: doc.print_(p))
        dlg.exec()

    @safe
    def print_report(self) -> None:
        if not self._ready():
            return
        from PySide6.QtPrintSupport import QPrintDialog
        printer = self._printer()
        if QPrintDialog(printer, self).exec():
            self._document().print_(printer)

    @safe
    def export_pdf(self) -> None:
        security.require("export")
        if not self._ready():
            return
        path = fr.unique_path("تقرير_المتابعة", "pdf")
        self._document().print_(self._printer(str(path)))
        fr.audit_export("follow_report_pdf", sum(fr.summary(self.data["grouped"]).values()), path)
        info(self, f"تم التصدير بنجاح\n{path}")

    @safe
    def export_word(self) -> None:
        if not self._ready():
            return
        info(self, f"تم التصدير بنجاح\n{fr.export_word(self.data)}")
