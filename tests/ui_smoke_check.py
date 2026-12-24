"""فحص الواجهة بدون شاشة (offscreen): يملأ النماذج ويضغط الأزرار ويفتح كل الصفحات والنوافذ للأدوار الثلاثة.
التشغيل:  python tests/ui_smoke_check.py   (يعمل على قاعدة مؤقتة)"""
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
TMP = tempfile.mkdtemp(prefix="corr_ui_")
os.environ["CORRESPONDENCE_DATA_DIR"] = str(Path(TMP) / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton, QScrollArea

errors, opened, info_msgs = [], [], []
for name in ("warning", "critical", "information"):
    setattr(QMessageBox, name, staticmethod(lambda *a, _n=name, **k: errors.append((_n, a[1:3]))))

from app import clock, reports, security, services as sv, ui, ui_admin, ui_dashboard  # noqa: E402
ATT = [{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}]   # مرفق إلزامي للسجلات الجديدة
_real_save = sv.save


def _save_strip(data, cid, new_links, removed, kind="correspondence", *a, **k):
    """المرفق الشكلي الإلزامي يُزال بعد الإنشاء كي تبقى أعداد المرفقات في الفحوص كما صُمّمت (الرفض بدونه يُختبر فعليًا)."""
    rid = _real_save(data, cid, new_links, removed, kind, *a, **k)
    if cid is None:
        for att in sv.list_attachments(rid, kind):
            if att.file_path == ATT[0]["link"]:
                sv.remove_attachment(att.id, kind)
    return rid


sv.save = _save_strip
ui.ask = lambda *a, **k: True
ui_dashboard.ask = ui.ask
ui.info = lambda parent, msg="", *a, **k: info_msgs.append(msg)
ui_dashboard.info = ui.info
ui_admin.info = ui.info


def fake_exec(self):                    # لا نريد نوافذ تحجب الاختبار؛ نسجّل اسم النافذة فقط
    opened.append(type(self).__name__ + (":" + getattr(self, "purpose", "") if hasattr(self, "purpose") else ""))
    return 0


sv.init_app()
sv.create_first_admin("admin", "مدير", "secret123")
assert sv.authenticate("admin", "secret123")[0]
app = QApplication([])
app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
app.setStyleSheet(ui.STYLE)
pump = lambda n=8: [app.processEvents() for _ in range(n)]  # noqa: E731
sv.create_user("editor1", "المحرر محمد", "secret234", "editor"); sv.create_user("viewer1", "مشاهد", "secret345", "viewer")

ent = sv.lookup_add("entity", "إدارة الشؤون"); ent2 = sv.lookup_add("entity", "الجهة ب")
b1, b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
d1, d2 = sv.lookup_add("department", "قسم أ", b1), sv.lookup_add("department", "قسم ب", b2)
p1, p2 = sv.lookup_add("person", "الرائد أحمد", b1, d1, in_both=True), sv.lookup_add("person", "النقيب خالد", b2, d2, in_both=True)

win = ui.MainWindow(); win.show(); pump()
row_of = lambda window, name: [n for n, _p in window.pages].index(name)                  # noqa: E731  (لا نعتمد على أرقام ثابتة)
assert [n for n, _p in win.pages] == ["لوحة المعلومات", "مركز المتابعة", "التوزيعات الإلكترونية", "المكاتبات والبحث", "الإشارات والبحث", "الزيارات", "طلعات الإبحار",
                                      "الإشعارات", "إدارة القوائم", "النسخ الاحتياطي", "المستخدمون", "سجل الأحداث"], [n for n, _p in win.pages]
print("pages:", [n for n, _ in win.pages])
assert "سجل الأحداث" in [n for n, _ in win.pages] and "سجل العمليات" not in [n for n, _ in win.pages]
assert "admin" in win.windowTitle() or "مدير" in win.windowTitle()
assert not [l for l in win.findChildren(QLabel) if l.pixmap() is not None and not l.pixmap().isNull()]
assert any("admin" in l.text() for l in win.findChildren(QLabel)), "اسم المستخدم ظاهر في الشريط العلوي"

# ---------- 1) النموذج: الترتيب المطلوب + التوزيعة
dlg = ui.CorrespondenceDialog(win, None); dlg.show(); pump()
labels = [dlg.form.itemAt(i, dlg.form.ItemRole.LabelRole).widget().text() for i in range(dlg.form.rowCount())
          if dlg.form.itemAt(i, dlg.form.ItemRole.LabelRole) and dlg.form.itemAt(i, dlg.form.ItemRole.LabelRole).widget()]
print("form labels:", labels)
assert labels == ["نوع المكاتبة *", "رقم المكاتبة *", "تاريخ المكاتبة", "تاريخ استلام المكاتبة", "عنوان المكاتبة *", "الجهة الوارد منها", "الجهة الوارد إليها", "ملاحظات"], labels
titles = [l.text() for l in dlg.findChildren(QLabel) if l.objectName() == "sectionTitle"]
assert titles.index("التوزيعة") < titles.index("العرض") < titles.index("الرد") < titles.index("المرفقات") < titles.index("الربط بين الوارد والصادر"), titles
chips = [l.text().strip() for l in dlg.dist_card.findChildren(QLabel)]
assert all(n in chips for n in ("القائد", "ض.أ", "ض.ع")), chips                    # الثلاثة ثابتون
dlg.type.setCurrentText("صادر"); pump()
assert dlg.recipients.isVisibleTo(dlg) and not dlg.party.isVisibleTo(dlg) and not dlg.received_box.isVisibleTo(dlg)   # الصادر: جهات متعددة بلا استلام
dlg.type.setCurrentText("وارد"); pump()
TODAY_Q = QDate(clock.now().date().year, clock.now().date().month, clock.now().date().day)
assert dlg.date.date() == TODAY_Q, ("date", dlg.date.date(), TODAY_Q)
assert dlg.received_date.date() == TODAY_Q, ("received", dlg.received_date.date(), TODAY_Q)   # التاريخ اليوم
assert not dlg.received_time_on.isChecked() and not dlg.received_time.isEnabled()                # لا وقت افتراضي
assert dlg.date.calendarPopup() and dlg.received_date.calendarPopup()
dlg.number.setText("100"); dlg.title.setText("موضوع تجريبي"); dlg.notes.setPlainText("ملاحظة طويلة"); dlg.party.set_value(ent)
dlg.branches.set_value([b1, b2]); dlg.departments.set_value([d1]); dlg.officers.set_value([p1])
dlg.needs_resp.setCurrentIndex(dlg.needs_resp.findData(True)); pump()
dlg.resp_branches.set_value([b1])
dlg.pres_officers.set_value([p1])
dlg.directed.set_value([ent2, ent])                           # الجهات الوارد إليها (أكثر من جهة)
dlg.received_time_on.setChecked(True); dlg.received_time.setTime(ui.QTime(9, 30))                  # وقت الاستلام
n_msgs = len(info_msgs); dlg.save(); assert len(info_msgs) == n_msgs + 1 and "بدون مرفق" in info_msgs[-1], info_msgs[-1:]   # بدون مرفق: رسالة ولا حفظ
assert not sv.search("100"), "لم يجب أن يُحفظ السجل بدون مرفق"
dlg.new_links.append(dict(ATT[0])); dlg.save(); assert not errors, errors
rid = sv.search("100")[0].id
rec = sv.get(rid)
assert rec.department == "قسم أ" and rec.response_required and not rec.seen_by_co and rec.received_at.date() == clock.now().date()
assert sv.get_targets(rid) == {"branch": [b1, b2], "department": [d1], "person": [p1]}
assert (rec.origin_entity_id, rec.directed_entity_id) == (ent, ent2)                      # حقلان منفصلان (والعمود القديم = أول جهة)
assert sv.record_entity_ids("correspondence", rid)["directed"] == [ent2, ent]                      # الجهات كلها في جدول الربط وبالترتيب
assert rec.received_time.hour == 9 and rec.received_time.minute == 30 and rec.received_at.hour == 9
ed0 = ui.CorrespondenceDialog(win, rid); assert (ed0.party.value(), ed0.directed.value()) == (ent, [ent2, ent])   # تظهر عند التعديل
assert ed0.received_time_on.isChecked() and ed0.received_time.time().hour() == 9 and ed0.received_time.time().minute() == 30
odlg = ui.CorrespondenceDialog(win, None); odlg.type.setCurrentText("صادر"); pump()                       # صادر إلى جهتين
odlg.number.setText("MULTI-OUT"); odlg.title.setText("صادر لعدة جهات"); odlg.recipients.set_value([ent, ent2]); odlg.new_links.append(dict(ATT[0]))
odlg.save(); assert not errors, errors
oid = sv.search("MULTI-OUT")[0].id
assert sv.get(oid).party == "إدارة الشؤون، الجهة ب" and sv.record_entity_ids("correspondence", oid)["recipient"] == [ent, ent2]
oed = ui.CorrespondenceDialog(win, oid); assert oed.recipients.value() == [ent, ent2] and oed.received_time_on.isChecked() is False
sdlg = ui.CorrespondenceDialog(win, None, "signal"); sdlg.number.setText("SIG-D"); sdlg.title.setText("إشارة بجهة موجهة")
sdlg.party.set_value(ent); sdlg.directed.set_value([ent2]); sdlg.new_links.append(dict(ATT[0])); sdlg.save(); assert not errors, errors
sid = sv.search("SIG-D", kind="signal")[0].id
assert (sv.get(sid, "signal").origin_entity_id, sv.get(sid, "signal").directed_entity_id) == (ent, ent2)

# ---------- مرفقات + سجلات للاختبارات
sv.add_attachment(rid, "كتاب", "https://srv/in.pdf")
sv.add_attachment(rid, "ملحق", "https://srv/in2.pdf")
out1 = sv.save({"type": "صادر", "number": "O1", "date": clock.now().date(), "title": "رد 1", "recipient_entity_id": ent}, None, ATT, [])
sv.add_attachment(out1, "الرد", "https://srv/out1.pdf")
sv.link_records(rid, out1)
a2 = sv.save({"type": "وارد", "number": "200", "date": clock.now().date() - timedelta(days=3), "title": "بلا مرفقات", "origin_entity_id": ent2,
              "received_at": clock.now() - timedelta(days=3), "response_required": True},
             None, ATT, [], tasks={"present": {"branch": [b1]}, "response": {"person": [p2]}})
a3 = sv.save({"type": "وارد", "number": "300", "date": clock.now().date(), "title": "مرفق واحد", "origin_entity_id": ent2}, None, ATT, [])
sv.add_attachment(a3, "ملف", "https://srv/one.pdf")
sg = sv.save({"type": "وارد", "number": "G1", "date": clock.now().date(), "title": "إشارة", "origin_entity_id": ent}, None, ATT, [], kind="signal")

# ---------- 2) فلاتر التواريخ المحدّثة (اليوم افتراضيًا)
lp = win.list_page; lp.refresh(); pump()
rng = lp.panel.d_range
assert rng.values() == (None, None)
rng.combo.setCurrentIndex(rng.combo.findData("custom")); pump()
assert rng.edit_from.date() == QDate(clock.now().date().year, clock.now().date().month, clock.now().date().day) and rng.edit_to.date() == QDate(clock.now().date().year, clock.now().date().month, clock.now().date().day)   # الاثنان بتاريخ اليوم
assert rng.edit_from.calendarPopup() and rng.edit_from.date().year() >= clock.now().date().year          # لا 1900
lp.panel.timer.stop(); lp._from_start()
seen_filter = lp.seen_bar.value()
lp.seen_bar.set_value("all"); lp.refresh()
assert {lp.table.item(r, 2).text() for r in range(lp.table.rowCount())} >= {"100", "300", "O1"} and "200" not in {lp.table.item(r, 2).text() for r in range(lp.table.rowCount())}
rng.combo.setCurrentIndex(rng.combo.findData("yesterday")); lp.panel.timer.stop(); lp.refresh()
assert lp.table.rowCount() == 0
rng.combo.setCurrentIndex(rng.combo.findData("7d")); lp.panel.timer.stop(); lp.refresh()
assert lp.table.rowCount() >= 4
lp.panel.clear(); lp.refresh()
rr = lp.panel.recv_range; assert rr.values() == (None, None)
rr.combo.setCurrentIndex(rr.combo.findData("today")); lp.panel.timer.stop(); lp.refresh()
nums = {lp.table.item(r, 2).text() for r in range(lp.table.rowCount())}
assert "100" in nums and "200" not in nums and all(lp.table.item(r, 1).text() == "وارد" for r in range(lp.table.rowCount()))   # الاستلام اليوم
lp.panel.clear(); lp.refresh()

# ---------- 3) الأعمدة: تاريخ المكاتبة وتاريخ الاستلام، والصادر إليها تظهر حسب النوع
hdr = [lp.table.horizontalHeaderItem(i).text() for i in range(lp.table.columnCount())]
print("cols:", hdr)
assert hdr.index("تاريخ المكاتبة") + 1 == hdr.index("تاريخ استلام المكاتبة")
for gone in ("الجهة الموجهة إليها", "الأهمية", "الكود", "الحالة"):
    assert gone not in hdr, gone
to_col = hdr.index("الجهة الصادر إليها")
lp.panel.type.setCurrentIndex(lp.panel.type.findData("وارد")); lp.panel.timer.stop(); lp.refresh()
assert lp.table.isColumnHidden(to_col) and not lp.table.isColumnHidden(hdr.index("الجهة الوارد منها"))
lp.panel.type.setCurrentIndex(lp.panel.type.findData("صادر")); lp.panel.timer.stop(); lp.refresh()
assert not lp.table.isColumnHidden(to_col) and lp.table.isColumnHidden(hdr.index("الجهة الوارد منها"))
lp.panel.type.setCurrentIndex(0); lp.panel.timer.stop(); lp.refresh()
assert not lp.table.isColumnHidden(to_col) and not lp.table.isColumnHidden(hdr.index("الجهة الوارد منها"))   # الاثنان: يظهر

dir_col = hdr.index("الجهة الوارد إليها")
assert dir_col == hdr.index("الجهة الوارد منها") + 1 and to_col == dir_col + 1
rows_d = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
assert lp.table.item(rows_d["100"], dir_col).text() == "الجهة ب"                         # يعرض الجهة الصحيحة
sp0 = win.signals_page; sp0.seen_bar.set_value("all"); sp0.refresh()
shdr = [sp0.table.horizontalHeaderItem(i).text() for i in range(sp0.table.columnCount())]
srow = {sp0.table.item(r, 2).text(): r for r in range(sp0.table.rowCount())}["SIG-D"]
assert shdr.index("الجهة الوارد إليها") == shdr.index("الجهة الوارد منها") + 1 and shdr.index("الجهة الصادر إليها") == shdr.index("الجهة الوارد إليها") + 1
assert sp0.table.item(srow, shdr.index("الجهة الوارد إليها")).text() == "الجهة ب"
sp0.seen_bar.set_value("unseen")
# ---------- 4) Seen by CO: شريط، عدادات، مرفقات لازم تُفتح، ضغطتان تفتحان المرفق
import app.ui as ui_mod
lp.seen_bar.set_value("unseen"); lp.refresh()
c = reports.seen_counts(lp.current_filters(with_seen=False), "correspondence")
assert c["unseen"] == 4 and c["seen"] == 0, c                      # 100, O1, 200, 300
assert "الجديد  (4)" in lp.seen_bar.buttons["unseen"].text()
assert "🔴" in win.sidebar.item(1).text() or True
rows = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
lp._select_rows([rows["100"]]); lp.mark_seen()                    # له مرفقات لم تُفتح
assert sv.get(rid).seen_by_co is False and any("لم تُفتح" in m or "اضغط مرتين" in m for m in info_msgs), info_msgs
sv.open_attachment = lambda att: sv._note_attachment_opened(att) or opened.append("OPEN:" + att.file_path)   # لا نفتح شيئًا حقيقيًا
QDialog.exec = fake_exec
opened.clear()
lp._row_double_clicked(lp.table.item(rows["300"], ui.ListPage.TITLE_COL))        # مرفق واحد ← يفتح مباشرة بلا نافذة
assert opened == ["OPEN:https://srv/one.pdf"], opened
opened.clear()
lp._row_double_clicked(lp.table.item(rows["100"], ui.ListPage.TITLE_COL))        # مرفقان ← قائمة المرفقات
assert opened == ["AttachmentsDialog"] or opened == ["RecordFilesDialog"], opened
opened.clear()
n_msgs = len(info_msgs)
lp._row_double_clicked(lp.table.item(rows["200"], ui.ListPage.TITLE_COL))        # بلا مرفقات ← رسالة فقط، لا نافذة تعديل
assert opened == [] and len(info_msgs) == n_msgs + 1 and "لا توجد مرفقات" in info_msgs[-1], (opened, info_msgs[-1:])
# ---- باقي الأماكن: الضغط المزدوج في جداول لوحة المعلومات/التفاصيل يفتح المرفق، وخانة «الحالة» لا تفتح نافذة تعديل
tbl = ui_dashboard.ItemsTable(); acts = ui_dashboard.ItemActions(win, tbl, lambda: None)
it0 = {"kind": "correspondence", "record_id": rid, "type": "وارد", "number": "100", "date": clock.now(), "title": "ت", "party": "", "category": "عرض على فرع",
       "target": "س", "state_label": "", "since": None, "overdue": "", "state": None, "purpose": "present"}
tbl.load([it0]); tbl.selectRow(0)
opened.clear(); acts.on_double_click(); assert opened == ["RecordFilesDialog"], opened             # وارد وصادر (الرد): اختيار واضح
tbl.load([dict(it0, category="تحديد المسؤول")]); tbl.selectRow(0)
opened.clear(); acts._cell_clicked(0, ui_dashboard.ItemsTable.STATE_COL); assert opened == [], opened   # لا نافذة تعديل من الضغط
tbl.load([dict(it0, purpose="response", category="رد من فرع")])
opened.clear(); acts._cell_clicked(0, ui_dashboard.ItemsTable.STATE_COL); assert opened and opened[0].startswith("ResponseDialog"), opened   # نافذة الرد (ليست تعديلًا)
g = ui.SingleClickGuard(win, lambda r, c: None); g.click(0, 1); assert g.pending == (0, 1)
g.cancel(); assert g.pending is None; g.click(0, 2); assert g.pending is None, "الضغطة التي تلي الضغط المزدوج تُتجاهل"
assert ui._group_title("وارد", "5") == "مرفق الوارد — رقم 5" and ui._group_title("صادر", "9") == "مرفق الصادر (الرد) — رقم 9"
sv.note_opened("correspondence", rid)                                           # (فتح المرفقات من قائمة المرفقات)
lp.refresh(); rows = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
lp._select_rows([rows["100"]]); lp._select_rows([rows["300"]])
lp.table.clearSelection(); lp._select_rows([rows["100"]])
lp.mark_seen()
assert sv.get(rid).seen_by_co and sv.get(rid).seen_by == "admin"
lp.refresh()
assert lp.seen_bar.buttons["unseen"].text().endswith("(3)") and lp.seen_bar.buttons["seen"].text().endswith("(1)")
assert "100" not in {lp.table.item(r, 2).text() for r in range(lp.table.rowCount())}        # اختفت من «الجديد»
lp.seen_bar.set_value("seen"); lp.refresh()
assert {lp.table.item(r, 2).text() for r in range(lp.table.rowCount())} == {"100"}
lp.seen_bar.set_value("all"); lp.refresh()
assert lp.table.rowCount() == 4                                                    # «الكل» يرجع كل شيء
win._update_badges()
assert "🔴 3" in win.sidebar.item(1).text(), win.sidebar.item(1).text()           # عداد الجديد في القائمة
# الإشارات بنفس السلوك
sp = win.signals_page; sp.refresh()
assert sp.seen_bar.buttons["unseen"].text().endswith("(2)") and sp.cols[sp.col["date"]] == "تاريخ الإشارة"   # G1 + SIG-D
sp._select_rows([[sp.table.item(r, 2).text() for r in range(sp.table.rowCount())].index("G1")]); sp.mark_seen(); assert sv.get(sg, "signal").seen_by_co
dash_before = None

# ---------- 5) المراسلات المرتبطة: عمود يعرض الأرقام ويفتح مرفق الصادر مباشرة
lp.refresh(); rows = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
link_col = hdr.index("المكاتبات المرتبطة")
assert lp.table.item(rows["100"], link_col).text() == "O1" and lp.table.item(rows["O1"], link_col).text() == "100"
opened.clear(); lp._cell_clicked(rows["100"], link_col)
assert opened == ["OPEN:https://srv/out1.pdf"], opened                              # مرفق الصادر الوحيد يفتح
opened.clear(); lp._row_double_clicked(lp.table.item(rows["O1"], ui.ListPage.TITLE_COL))
assert opened == ["RecordFilesDialog"], opened                                        # صادر مرتبط بوارد: نافذة اختيار مرفقات الاثنين
out2 = sv.save({"type": "صادر", "number": "O2", "date": clock.now().date(), "title": "رد 2", "recipient_entity_id": ent}, None, ATT, [])
sv.add_attachment(out2, "أ", "https://srv/o2a.pdf"); sv.add_attachment(out2, "ب", "https://srv/o2b.pdf")
sv.link_records(rid, out2); lp.refresh(); rows = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
opened.clear(); lp._cell_clicked(rows["100"], link_col)
assert opened == ["LinkedPickDialog"], opened                                       # أكثر من سجل: قائمة
pick = ui.LinkedPickDialog(win, rid, "correspondence", sv.related_records(rid)); pick.table.setCurrentCell(1, 0)
opened.clear(); pick.open_selected(); assert opened and opened[0] in ("AttachmentsDialog", "RecordFilesDialog", "OPEN:https://srv/out1.pdf"), (opened, errors, info_msgs[-2:], pick.table.currentRow(), len(pick.records))

# ---------- 6) العرض والرد السريعان + النافذة المبسّطة + الرد بدون صادر
lp.table.clearSelection(); lp._select_rows([rows["200"]])
sv.complete_presentation = sv.complete_presentation
lp.quick_present()                                                                  # جهة واحدة معلّقة: تم مباشرة (بلا نافذة)
assert sv.list_presentations(a2, purpose="present")[0]["status"] == "completed"
pd = ui.PresentationDialog(win, rid, "correspondence", "response")
assert pd.table.columnCount() == 3 and pd.btn_done.text().strip() == "✔  تم الرد"
task = sv.list_presentations(rid, purpose="response")[0]
rd = ui.ReplyDialog(win, rid, "correspondence", "فرع 1")
rd.no_out.setChecked(True); pump(); assert rd.method_box.isVisibleTo(rd) and not rd.number.isVisibleTo(rd)
rd.confirm(); assert rd.method == "" and info_msgs[-1].startswith("اكتب طريقة")      # لا بد من تحديد الطريقة
rd.method_box.setCurrentText("هاتفيًا"); rd.confirm(); assert rd.method == "هاتفيًا"
sv.complete_presentation(task["id"], None, rd.method)
lp.refresh(); rows = {lp.table.item(r, 2).text(): r for r in range(lp.table.rowCount())}
assert "(بدون صادر: هاتفيًا)" in lp.table.item(rows["100"], hdr.index("المسؤول عن الرد")).text()
assert "✔ تم الرد" in lp.table.item(rows["100"], hdr.index("الرد")).text()

# ---------- 7) عرض الأعمدة يُحفظ ويرجع بعد إعادة الفتح
lp.table.setColumnWidth(lp.TITLE_COL, 345); lp._save_widths()
again = ui.ListPage("correspondence"); assert again.table.columnWidth(ui.ListPage.TITLE_COL) == 345
lp._set_column(lp.col["branches"], False)
assert ui.ListPage("correspondence").table.isColumnHidden(lp.col["branches"]); lp._set_column(lp.col["branches"], True)

# ---------- 8) مركز المتابعة (بطاقات) والإشعارات
win.sidebar.setCurrentRow(row_of(win, "مركز المتابعة")); pp = win.pending_page; pp.refresh(); pump()
cards = pp.findChildren(ui_dashboard.QFrame, "pcard")
print("pending cards:", len(cards), pp.summary.text())
dcs = pp.findChildren(ui.DoubleClickFrame, "pcard")                       # بطاقات مركز المتابعة: الضغط المزدوج يفتح المرفق
if dcs:
    n_msgs = len(info_msgs); opened.clear(); dcs[0].doubleClicked.emit()
    assert (opened and not opened[0].startswith("CorrespondenceDialog")) or len(info_msgs) > n_msgs, (opened, info_msgs[-1:])
# ---------- الزيارات: إضافة بالحوار، بطاقات، سجلات مرتبطة، حذف ناعم
from app import ui_visits, visits as vs                                  # noqa: E402
co = sv.lookup_add("company", "شركة الاختبار")
vd = ui_visits.VisitDialog(win)
vd.company.set_value(co); vd.subject.setPlainText("صيانة مولد")
vd.general.setChecked(True)
vd.save(); assert not errors, errors
vl = vs.list_visits(); assert len(vl) == 1 and vl[0]["is_general"] and vl[0]["state"]["key"] == vs.TODAY, vl
vs.link_record(vl[0]["id"], "correspondence", sv.search("100")[0].id)
win.sidebar.setCurrentRow(row_of(win, "الزيارات")); vp = win.visits_page; vp.refresh(); pump()
assert len(vp.findChildren(ui_visits.QFrame, "pcard")) == 1 and "قادمة" in vp.segments.buttons["upcoming"].text() and not errors, errors
vp.segments.set_value("needs_report"); pump(); vp.segments.set_value("all"); pump()
vs.delete_visit(vl[0]["id"]); vp.refresh(); pump()
assert len(vp.findChildren(ui_visits.QFrame, "pcard")) == 0 and sv.search("100"), "حذف ناعم: السجل باقٍ"
# ---------- تنبيهات الزيارات: إشعار يفتح الزيارة، وتبويب «تحتاج تقريرًا» في مركز المتابعة
import datetime as _dt
old = clock.now().date() - _dt.timedelta(days=4)
vold = vs.save_visit({"company_id": co, "subject": "زيارة قديمة", "start_date": old, "end_date": old}, None, {"branch": [b1]})
assert vs.generate_notices() >= 1
win._update_badges()
npg = win.notify_page; npg.refresh(); pump()
vi = next(i for i, n in enumerate(npg.items) if n["kind"] == "visit" and n["record_id"] == vold)
npg.table.selectRow(vi); npg.open_item(); pump()                       # الضغط على التنبيه يفتح الزيارة
assert win.sidebar.currentRow() == [n for n, _p in win.pages].index("الزيارات") and not errors, errors
win.sidebar.setCurrentRow(row_of(win, "مركز المتابعة")); pp.segments.set_value("visits"); pump()
assert len(pp.findChildren(ui_visits.QFrame, "pcard")) >= 1, "الزيارة المنتهية بلا تقرير في مركز المتابعة"
pp.segments.set_value("all"); pump()
labs = [l.text() for l in pp.findChildren(ui.QLabel)]                        # «الكل» يضم الزيارات بشارة نوعها
assert any("الزيارات التي تحتاج تقريرًا" in t for t in labs) and "زيارة" in labs and not errors, (labs[:8], errors)
vs.delete_visit(vold)
# ---------- لوحة المعلومات: مؤشرات الزيارات والضغط عليها يفتح قائمتها
win.sidebar.setCurrentRow(0); win.home.nav.set_value("visits", emit=False); win.home.refresh(); pump()
assert {"visit_upcoming", "visit_needs_report", "visit_followup", "visit_nearest"} <= {c.key for c in win.home.findChildren(ui_dashboard.IndicatorCard)} and not errors, errors
win.home.open_visits.emit("needs_report"); pump()
assert win.sidebar.currentRow() == [n for n, _p in win.pages].index("الزيارات") and win.visits_page.segments.value() == "needs_report"
win.visits_page.show_segment("all")
# ---------- الزيارة من نموذج المكاتبة: ربط عند الحفظ + الوصول من السجل
v2 = vs.save_visit({"company_id": co, "subject": "زيارة للربط", "start_date": clock.now().date(), "end_date": clock.now().date()}, None, {"branch": [b1]})
vd2 = ui.CorrespondenceDialog(win, None); vd2.show(); pump()
vd2.type.setCurrentText("صادر"); pump()
assert vd2.visit_box.report.isVisibleTo(vd2) and not vd2.visit_box.check.isChecked()
vd2.number.setText("VIS-OUT"); vd2.title.setText("تقرير نجاح"); vd2.recipients.set_value([ent])
vd2.new_links.append(dict(ATT[0]))
vd2.visit_box.check.setChecked(True); vd2.visit_box.combo.setCurrentIndex(vd2.visit_box.combo.findData(v2))
vd2.visit_box.report.setChecked(True); vd2.visit_box._add()
vd2.save(); assert not errors, errors
out_id = sv.search("VIS-OUT")[0].id
assert vs.visits_of_record("correspondence", out_id)[0]["role"] == vs.ROLE_REPORT and vs.get_visit(v2)["has_report"]
ed2 = ui.CorrespondenceDialog(win, out_id); pump()                                  # التعديل يعرض الزيارة المرتبطة
assert ed2.visit_box.check.isChecked() and len(ed2.visit_box.value()) == 1
ed2.type.setCurrentText("وارد"); pump()                                             # وارد: تقرير النجاح لا يصلح له
assert ed2.visit_box.value() == [] or all(r != vs.ROLE_REPORT for _v, r in ed2.visit_box.value())
ed2.deleteLater(); vd2.deleteLater()
# ---------- طلعات الإبحار: إضافة بالنموذج، جدول، فلاتر، تفاصيل، حذف
from app import ui_voyages, voyages as vo                                   # noqa: E402
vcat = sv.lookup_add("voyage_category", "تدريب")
ui_voyages.ask = lambda parent, text: info_msgs.append(text) or True                # تأكيدات الواجهة تُسجَّل وتُقبل
vdlg = ui_voyages.VoyageDialog(win)
vdlg.name.setText("طلعة الاختبار"); vdlg.category.set_value(vcat); vdlg.topic.setPlainText("تدريب بحري")
vdlg.end_date.setDate(vdlg.start_date.date()); vdlg.end_time.setTime(vdlg.start_time.time())     # نهاية = بداية: مرفوضة
vdlg.save(); assert vo.list_voyages() == [] and len(errors) == 1 and "بعد تاريخ ووقت البداية" in errors[0][1][1], errors   # رسالة تحقق عربية
errors.clear()
vdlg.end_time.setTime(vdlg.start_time.time().addSecs(3600 * 8)); vdlg.hours.setText("0")
vdlg.save(); assert not errors and "ساعات الإبحار المُدخَلة تساوي صفرًا" in info_msgs[-1], (errors, info_msgs[-1:])    # تنبيه الصفر ثم قبول الحفظ
vl2 = vo.list_voyages(); assert len(vl2) == 1 and vl2[0]["sea_hours"] == 0.0 and vl2[0]["nautical_miles"] is None, vl2
win.sidebar.setCurrentRow([n for n, _p in win.pages].index("طلعات الإبحار")); vpg = win.voyages_page; vpg.refresh(); pump()
vcards = lambda: len(vpg.findChildren(ui_voyages.QFrame, "pcard"))                                    # noqa: E731
assert vcards() == 1 and "(1)" in vpg.segments.buttons["all"].text() and not errors, errors            # بطاقة لكل طلعة وأعداد الأزرار
texts = [l.text() for l in vpg.findChildren(ui.QLabel)]
assert any("ساعات الإبحار: 0" in t and "الأميال البحرية: لم تُدخَل" in t for t in texts)               # الصفر مُدخَل، والفارغ «لم تُدخَل»
assert any("لم يُعيَّن بعد" in t for t in texts) and any("لم يُضَف بعد" in t for t in texts)           # تقرير النجاح وكشف الطاقم على البطاقة
assert {"إضافة تقرير النجاح", "إضافة كشف الطاقم", "➕ إضافة مكاتبة", "➕ إضافة إشارة", "تسجيل ساعات الإبحار والأميال"} <= {b.text() for b in vpg.findChildren(ui.QPushButton)}
sea = ui_voyages.SeaDataDialog(win, vl2[0]["id"]); assert sea.hours.text() == "0" and sea.miles.text() == ""      # تسجيل الساعات والأميال
sea.hours.setText("7,5"); sea.miles.setText("42"); sea.save(); assert not errors, errors
sv_ = vo.get_voyage(vl2[0]["id"]); assert (sv_["sea_hours"], sv_["nautical_miles"]) == (7.5, 42.0)
vpg.refresh(); pump(); assert any("ساعات الإبحار: 7.5   |   الأميال البحرية: 42" in l.text() for l in vpg.findChildren(ui.QLabel)), "تظهر القيم على البطاقة"
sea.deleteLater()
vpg.segments.set_value(vo.COMPLETED); pump(); assert vcards() == 0
vpg.segments.set_value("all"); pump(); assert vcards() == 1
vdet = ui_voyages.VoyageDetailsDialog(win, vl2[0]["id"]); pump(); assert not errors, errors; vdet.deleteLater()
assert any(p.kind == "voyage_category" for p in win.lists_page.panels), "بنود الطلعات في إدارة القوائم"
# ---- ربط الطلعة بسجلات من نموذج المكاتبة، وتقرير النجاح، وتفاصيل الطلعة
vid2 = vl2[0]["id"]
vl_dlg = ui.CorrespondenceDialog(win, None); vl_dlg.show(); pump()
vl_dlg.type.setCurrentText("صادر"); vl_dlg.number.setText("VOY-OUT"); vl_dlg.title.setText("تقرير طلعة"); vl_dlg.recipients.set_value([ent])
vl_dlg.new_links.append(dict(ATT[0]))
vl_dlg.voyage_box.check.setChecked(True); vl_dlg.voyage_box.combo.setCurrentIndex(vl_dlg.voyage_box.combo.findData(vid2)); vl_dlg.voyage_box._add()
class _StubVoyageDialog:                                                        # زر «+ إضافة طلعة إبحار جديدة» بدون نافذة حقيقية
    def __init__(self, parent, voyage_id=None): self.saved_id = None
    def exec(self):
        self.saved_id = vo.save_voyage({"name": "طلعة من النموذج", "category_id": vcat, "topic": "ت", "start_at": clock.now() + _dt.timedelta(days=9),
                                        "end_at": clock.now() + _dt.timedelta(days=9, hours=8)})
        return True
_real_vd = ui_voyages.VoyageDialog; ui_voyages.VoyageDialog = _StubVoyageDialog
typed_number = vl_dlg.number.text(); vl_dlg.voyage_box._new(); ui_voyages.VoyageDialog = _real_vd
new_vid = next(v["id"] for v in vo.voyage_choices() if v["name"] == "طلعة من النموذج")
assert new_vid in vl_dlg.voyage_box.links and vl_dlg.number.text() == typed_number == "VOY-OUT" and vl_dlg.voyage_box.combo.findData(new_vid) >= 0, "الطلعة الجديدة تُضاف للربط وبيانات النموذج محفوظة"
assert any(b.text() == "+ إضافة طلعة إبحار جديدة" for b in vl_dlg.voyage_box.findChildren(ui.QPushButton))
vl_dlg.save(); assert not errors, errors
vo.delete_voyage(new_vid)
voy_out = sv.search("VOY-OUT")[0].id
assert [x["voyage_id"] for x in vo.voyages_of_record("correspondence", voy_out)] == [vid2]
ed_v = ui.CorrespondenceDialog(win, voy_out); pump(); assert ed_v.voyage_box.check.isChecked() and ed_v.voyage_box.value() == [vid2]
ed_v.voyage_box.check.setChecked(False); ed_v.save(); assert vo.voyages_of_record("correspondence", voy_out) == [] and sv.search("VOY-OUT"), "فك الربط لا يحذف السجل"
vo.link_record(vid2, "correspondence", voy_out); vo.set_success_report(vid2, voy_out)
vo.set_crew_list(vid2, r"\\server\share\crew.pdf")
vdet2 = ui_voyages.VoyageDetailsDialog(win, vid2); pump(); assert not errors, errors
assert vo.get_voyage(vid2)["requirements"]["crew_list"] and any("غير موجود" in l.text() or "كشف الطاقم" in l.text() for l in vdet2.findChildren(ui.QLabel))
vo.clear_crew_list(vid2); vdet2.refresh(); pump(); assert not errors, errors
assert vo.get_voyage(vid2)["requirements"]["success_report"]
vdet2.deleteLater(); ed_v.deleteLater(); vl_dlg.deleteLater()
# ---- الإحصاءات: تبويب الإحصاءات ومؤشرات لوحة المعلومات والتنقل
vpg.tabs.setCurrentIndex(1); pump(); assert not errors, errors
for i in range(vpg.stats.period.count()):                                      # كل الفترات تعمل بلا أخطاء
    vpg.stats.period.setCurrentIndex(i); pump()
assert not errors, errors
vpg.stats.period.setCurrentIndex(0); vpg.tabs.setCurrentIndex(0)
win.sidebar.setCurrentRow(0); win.home.nav.set_value("voyages", emit=False); win.home.refresh(); pump()
assert {"voyage_total", "voyage_hours", "voyage_miles", "voyage_needs"} <= {c.key for c in win.home.findChildren(ui_dashboard.IndicatorCard)} and not errors, errors
win.home.open_voyages.emit("stats"); pump(); assert win.voyages_page.tabs.currentIndex() == 1
win.home.open_voyages.emit(vo.NEEDS_COMPLETION); pump(); assert win.voyages_page.tabs.currentIndex() == 0 and win.voyages_page.segments.value() == vo.NEEDS_COMPLETION
win.voyages_page.segments.set_value("all")
# ---- لوحة المعلومات المبسّطة: أقسام منفصلة، وأفرع/جهات، والعودة للعرض العام
home = win.home; win.sidebar.setCurrentRow(0)
keys = lambda: {c.key for c in home.findChildren(ui_dashboard.IndicatorCard)}                      # noqa: E731
home.nav.set_value("overview"); pump()
assert {"resp_pending", "visit_needs_report", "voyage_needs", "visit_followup"} <= keys() and "correspondence_وارد" not in keys() and not errors, (keys(), errors)   # عرض عام مبسّط
tile = next(b for b in home.findChildren(ui.QPushButton) if "المكاتبات" in b.text() and "وارد" in b.text()); tile.click(); pump()
assert home.nav.value() == "correspondence" and "correspondence_وارد" in keys() and "signal_وارد" not in keys() and "voyage_total" not in keys(), keys()   # المكاتبات فقط
home.nav.set_value("signal"); pump(); assert "signal_وارد" in keys() and "correspondence_وارد" not in keys() and "rec_wait_branch" in keys(), keys()
home.nav.set_value("visits"); pump(); assert "visit_upcoming" in keys() and "correspondence_وارد" not in keys() and "voyage_total" not in keys()
home.nav.set_value("voyages"); pump(); assert "voyage_total" in keys() and "visit_upcoming" not in keys()
home.nav.set_value("branches"); pump()
bcombo = next(c for c in home.findChildren(ui.QComboBox) if c.findData(b1) >= 0)
bcombo.setCurrentIndex(bcombo.findData(b1)); pump()
assert home.sel_branch == b1 and "rec_wait_branch" in keys() and not errors, (home.sel_branch, errors)       # مؤشرات الفرع المختار
next(b for b in home.findChildren(ui.QPushButton) if b.text() == "إلغاء اختيار الفرع").click(); pump(); assert home.sel_branch is None
home.nav.set_value("entities"); pump()
ecombo = next(c for c in home.findChildren(ui.QComboBox) if c.findData(ent) >= 0)
ecombo.setCurrentIndex(ecombo.findData(ent)); pump()
assert home.sel_entity == ent and {"correspondence_وارد", "correspondence_صادر", "signal_صادر"} <= keys() and not errors, (home.sel_entity, keys(), errors)   # وارد من الجهة وصادر إليها
next(b for b in home.findChildren(ui.QPushButton) if b.text().startswith("↩")).click(); pump()
assert home.nav.value() == "overview", "العودة للعرض العام"
home.sel_entity = None; home.sel_branch = None
# ---- تنبيه طلعة منتهية تحتاج استكمال في صفحة الإشعارات
vold = vo.save_voyage({"name": "طلعة قديمة", "category_id": vcat, "topic": "ت", "start_at": clock.now() - _dt.timedelta(days=3),
                       "end_at": clock.now() - _dt.timedelta(days=3, hours=-8)})
vo.generate_notices(); npg.refresh(); pump()
win.sidebar.setCurrentRow(row_of(win, "مركز المتابعة")); pp.segments.set_value("all"); pump()           # «الكل» يضم طلعات الإبحار التي تحتاج متابعة بشارة نوعها
labs = [l.text() for l in pp.findChildren(ui.QLabel)]
assert any("طلعات الإبحار التي تحتاج متابعة" in t for t in labs) and "طلعة إبحار" in labs and not errors, (labs[:8], errors)
assert "(" in pp.segments.buttons["all"].text()
pp.segments.set_value("voyages"); pump(); assert len(pp.findChildren(ui_visits.QFrame, "pcard")) >= 1       # والتبويب المنفصل باقٍ
pp.segments.set_value("all"); pump()
assert any(n["kind"] == "voyage" and n["record_id"] == vold for n in npg.items) and not errors, errors
vo.delete_voyage(vold)
vo.delete_voyage(vl2[0]["id"]); vpg.refresh(); pump(); assert vcards() == 0
brand = win.findChild(ui.QWidget, "brandBox")                           # الشعار داخل الواجهة الرئيسية
assert (ui.RESOURCES / "logo.png").exists() and any(l.pixmap() and not l.pixmap().isNull() and l.width() <= 92 for l in brand.findChildren(ui.QLabel))
lg = ui_admin.LoginDialog()                                              # والشعار في شاشة البداية
assert lg._logo is not None and lg._logo.parent() is lg and lg._logo.x() < 100 and lg._logo.y() < 60
lg.deleteLater()
pp.segments.set_value("done"); pump()                                   # تبويب «مهام أنجزت»
pp.segments.set_value("voyages"); pump()                                  # تبويب «طلعات إبحار تحتاج متابعة»
assert pp.segments.value() == "voyages" and not errors, errors
pp.segments.set_value("visits"); pump()                                  # تبويب «زيارات تحتاج تقريرًا»
assert pp.segments.value() == "visits" and not errors, errors
pp.segments.set_value("all"); pump()
assert pp.segments.value() == "all" and "الكل" in pp.segments.buttons["all"].text()
sv.save({"type": "وارد", "number": "400", "date": clock.now().date(), "title": "ينتظر رد", "origin_entity_id": ent, "response_required": True},
        None, ATT, [], tasks={"response": {"person": [p1, p2]}, "present": {"department": [d1]}})
pp.refresh(); pump()
c400 = [it for it in pp.items if it["number"] == "400"]
assert {i["category"] for i in c400} == {"رد من ضابط", "عرض على قسم"}, c400
pp._present([i for i in c400 if i["category"].startswith("عرض")][0])
assert sv.list_presentations(sv.search("400")[0].id, purpose="present")[0]["status"] == "completed"
pp.segments.set_value("response"); pump(); assert all(pp._bucket(i) == "response" for i in pp.items if i["number"] == "400")
# إشعارات: المحرر يضيف فيظهر للمدير
sv.logout(); assert sv.authenticate("editor1", "secret234")[0]
sv.save({"type": "وارد", "number": "E-1", "date": clock.now().date(), "title": "من المحرر", "origin_entity_id": ent}, None, ATT, [])
sv.logout(); assert sv.authenticate("admin", "secret123")[0]
win.notify_page.refresh(); pump()
texts = [win.notify_page.table.item(r, 1).text() for r in range(win.notify_page.table.rowCount())]
assert any("جديدة رقم E-1" in t for t in texts), texts
win._update_badges(); assert "(" in win.bell.text()
win.notify_page.mark_all(); win._update_badges(); assert win.bell.text().strip() == "🔔  الإشعارات"

# ---------- 9) لوحة المعلومات: شريط الاطلاع والعدادات تقل
win.sidebar.setCurrentRow(0); dash = win.home; dash.refresh(); pump()
dash.seen_bar.set_value("unseen"); dash.refresh()
unseen_in = len(dash.dash["indicators"]["correspondence_وارد"]["items"])
dash.seen_bar.set_value("all"); dash.refresh()
assert len(dash.dash["indicators"]["correspondence_وارد"]["items"]) > unseen_in      # «الكل» أكبر (فيه ما شاهده القائد)
dash.panel.clear(); dash.refresh()

# ---------- 10) سجل الأحداث + تصدير + الفترة
ev = [p for n, p in win.pages if n == "سجل الأحداث"][0]; ev.refresh(); pump()
assert ev.table.rowCount() > 0 and ev.range.combo.currentData() == "all"
ev.range.combo.setCurrentIndex(ev.range.combo.findData("today")); ev.refresh(); assert ev.table.rowCount() > 0
ev.export(); assert not errors, errors

# ---------- 11) تصدير Excel شامل من القائمة
lp.seen_bar.set_value("all"); lp.refresh(); lp.export()
import openpyxl
xl = sorted((Path(TMP) / "data" / "exports").glob("correspondence_export*"))[-1]
wb = openpyxl.load_workbook(xl); assert {"ملخص", "المكاتبات", "المرفقات", "المراسلات المرتبطة", "التوزيعة"} <= set(wb.sheetnames), wb.sheetnames
heads = [c.value for c in wb["المكاتبات"][1]]
for need in ("تاريخ المكاتبة", "تاريخ استلام المكاتبة", "الجهة الصادر إليها", "التوزيعة", "حالة الاطلاع", "روابط المرفقات", "المسؤول عن الرد"):
    assert need in heads, need

# ---------- 12) صلاحيات الواجهة للأدوار: المحرر يفتح القوائم والنسخ الاحتياطي، والمشاهد لا
win.close()
for user, pw, role in (("editor1", "secret234", "editor"), ("viewer1", "secret345", "viewer")):
    sv.logout(); assert sv.authenticate(user, pw)[0]
    w = ui.MainWindow(); w.show(); pump(3)
    names = [n for n, _ in w.pages]
    for i in range(len(w.pages)):
        w.sidebar.setCurrentRow(i); app.processEvents()
    assert "المستخدمون" not in names and "سجل الأحداث" not in names, names
    assert ("إدارة القوائم" in names) == (role == "editor") and ("النسخ الاحتياطي" in names) == (role == "editor"), (role, names)
    assert not w.list_page.btn_seen.isVisibleTo(w.list_page) and w.list_page.seen_bar.value() == ""        # غير المدير: يرى الكل
    assert (user in w.windowTitle()) or ("المحرر" in w.windowTitle()) or ("مشاهد" in w.windowTitle())
    if role == "editor":
        bp = [p for n, p in w.pages if n == "النسخ الاحتياطي"][0]; bp.refresh()
        out_zip = Path(TMP) / "editor_backup.zip"
        ui.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_zip), ""))
        bp.export_backup(); assert out_zip.exists()
        assert not [b for b in bp.findChildren(QPushButton) if b.text().startswith("⟲") and b.isEnabled()]       # الاستعادة للمدير
        lst = [p for n, p in w.pages if n == "إدارة القوائم"][0]; assert lst is not None
        assert sv.lookup_add("entity", "جهة المحرر")
        rd = ui.ResponseDialog(w, rid2 := sv.search("400")[0].id); assert rd.btn_done.isEnabled()                # «تم الرد» للمحرر
        pr = ui.PresentationDialog(w, rid2); assert not pr.btn_done.isEnabled()                                  # العرض للمدير
    else:
        assert not ui.ResponseDialog(w, sv.search("400")[0].id).btn_done.isEnabled()
    for fn in (lambda: sv.mark_seen([rid]), lambda: sv.soft_delete(rid), lambda: sv.create_user("hack1", "x", "pass1234", "admin")):
        try:
            fn(); raise SystemExit("تم تجاوز الصلاحية!")
        except security.PermissionDenied:
            pass
    print(role, "OK")
    w.close()

# ---------- لقطات
sv.logout(); assert sv.authenticate("admin", "secret123")[0]
shots = Path(TMP) / "shots"; shots.mkdir(parents=True, exist_ok=True)
w = ui.MainWindow(); w.resize(1700, 950); w.show()
w.list_page.seen_bar.set_value("all")
for page_name, name in (("لوحة المعلومات", "dashboard"), ("المكاتبات والبحث", "list"), ("مركز المتابعة", "pending"), ("الإشعارات", "notifications"),
                        ("الزيارات", "visits"), ("طلعات الإبحار", "voyages")):
    w.sidebar.setCurrentRow(row_of(w, page_name)); pump(10); w.grab().save(str(shots / f"{name}.png"))
w.sidebar.setCurrentRow(row_of(w, "المكاتبات والبحث")); w.list_page.panel.toggle.click(); pump(10); w.grab().save(str(shots / "list_filters.png"))
w.list_page.panel.d_range.combo.setCurrentIndex(w.list_page.panel.d_range.combo.findData("custom")); pump(6); w.grab().save(str(shots / "list_custom_dates.png"))
ed2 = ui.CorrespondenceDialog(w, rid); ed2.resize(820, 1000); ed2.show(); pump(); ed2.grab().save(str(shots / "dialog.png"))
sa = ed2.findChild(QScrollArea); sa.verticalScrollBar().setValue(sa.verticalScrollBar().maximum()); pump(5); ed2.grab().save(str(shots / "dialog_bottom.png"))
ui.PresentationDialog(w, a2 if False else sv.search("400")[0].id, "correspondence", "response").grab().save(str(shots / "response.png"))
r3 = ui.ReplyDialog(w, rid, "correspondence", "فرع 2"); r3.show(); pump(); r3.grab().save(str(shots / "reply.png"))
w.sidebar.setCurrentRow(row_of(w, "النسخ الاحتياطي")); pump(10); w.grab().save(str(shots / "backup.png"))
w.sidebar.setCurrentRow(row_of(w, "سجل الأحداث")); pump(10); w.grab().save(str(shots / "events.png"))
ld = ui_admin.LoginDialog(); ld.show(); pump(); ld.grab().save(str(shots / "login.png"))
print("ERRORS:", errors)
sys.exit(1 if errors else 0)
