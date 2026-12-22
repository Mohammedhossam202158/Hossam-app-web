"""اختبارات ربط المرفقات المحلية النسبية (storage.json + عمود store) بطبقة الخدمات والتصدير والنسخ الاحتياطي.
تحتاج: pip install -r requirements.txt   وتعمل على قاعدة ومجلدات مؤقتة ولا تلمس بيانات حقيقية.
التشغيل:  python -m unittest discover -s tests -v"""
import csv
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import attachment_store as astore, clock, paths, reports, security, services as sv  # noqa: E402
from app.database import Base, Session  # noqa: E402
from app.security import AppError, CurrentUser  # noqa: E402

EXT_HTTPS = "https://example.com/a.pdf"


def login(role="admin"):
    security.login(CurrentUser(1, role, role, role))


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


def make_layout(base: Path, prog="البرنامج", letters="مرفقات المكاتبات", signals="مرفقات الإشارات") -> Path:
    for name in (prog, letters, signals):
        (base / name).mkdir(parents=True, exist_ok=True)
    cfg = base / prog / paths.CONFIG_NAME
    cfg.write_text(json.dumps({"distribution_root": "..", "correspondence_attachments": letters, "signal_attachments": signals},
                              ensure_ascii=False), encoding="utf-8")
    return cfg


class TestStorageAttachments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        self.root = Path(tempfile.mkdtemp(prefix="corr_att_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.cfg_file = make_layout(self.root / "توزيع أول")
        self.use_config(self.cfg_file)
        self.cfg = paths.load_config(self.cfg_file)

    def use_config(self, cfg_file: Path):
        patcher = mock.patch.object(astore, "STORAGE_CONFIG_PATH", cfg_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        astore._cache.update(key=None, cfg=None, error=None)

    def new_file(self, store: str, *parts: str) -> Path:
        f = Path(self.cfg.stores[store]).joinpath(*parts)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"%PDF-test")
        return f

    def save_with(self, link: str, kind="correspondence", number="1") -> int:
        return sv.save(rec(number=number), None, [{"name": "", "link": link, "description": ""}], [], kind)

    def opened_path(self, att) -> Path:
        with mock.patch.object(sv, "_launch") as launch:
            sv.open_attachment(att)
        launch.assert_called_once()
        return Path(launch.call_args[0][0])

    # 1) إضافة مرفق محلي جديد وفتحه
    def test_new_local_attachment_is_stored_relative_and_opens(self):
        f = self.new_file("correspondence", "2026", "كتاب رقم 5.pdf")
        rid = self.save_with(str(f))
        att = sv.list_attachments(rid)[0]
        self.assertEqual((att.store, att.file_path, att.file_name), ("correspondence", "2026/كتاب رقم 5.pdf", "كتاب رقم 5.pdf"))
        self.assertEqual(self.opened_path(att), f)

    def test_store_follows_actual_folder_not_record_type(self):
        f = self.new_file("signals", "إشارة 1.pdf")
        rid = self.save_with(str(f), kind="correspondence", number="C1")          # ملف من مجلد الإشارات على مكاتبة
        self.assertEqual(sv.list_attachments(rid)[0].store, "signals")
        rid2 = self.save_with(str(self.new_file("correspondence", "x.pdf")), kind="signal", number="S1")
        self.assertEqual(sv.list_attachments(rid2, "signal")[0].store, "correspondence")

    def test_add_attachment_later_also_classifies(self):
        rid = self.save_with(EXT_HTTPS)
        f = self.new_file("correspondence", "لاحق.pdf")
        sv.add_attachment(rid, "لاحق", str(f), "")
        added = [a for a in sv.list_attachments(rid) if a.file_name == "لاحق"][0]
        self.assertEqual((added.store, added.file_path), ("correspondence", "لاحق.pdf"))

    # 7) الروابط الخارجية كما هي
    def test_external_links_stay_as_typed(self):
        for n, link in enumerate((EXT_HTTPS, "\\\\srv\\share\\x.pdf", "Z:\\مكان آخر\\x.pdf"), 1):
            with self.subTest(link=link):
                att = sv.list_attachments(self.save_with(link, number=f"E{n}"))[0]
                self.assertEqual((att.store, att.file_path), ("", link))
                self.assertEqual(sv.attachment_target(att), link)

    # 2) + 3) + 4) فتح بعد النقل وتغيير القرص (المخزن نسبي)
    def test_moving_all_three_folders_keeps_attachment_working(self):
        f = self.new_file("correspondence", "2026", "نقل.pdf")
        att = sv.list_attachments(self.save_with(str(f)))[0]
        moved_base = self.root / "قرص آخر" / "مكان جديد بمسافات"
        shutil.copytree(self.root / "توزيع أول", moved_base)
        shutil.rmtree(self.root / "توزيع أول")                                      # المكان القديم لم يعد موجودًا
        self.use_config(moved_base / "البرنامج" / paths.CONFIG_NAME)
        opened = self.opened_path(att)
        self.assertTrue(str(opened).startswith(str(moved_base)))
        self.assertTrue(opened.is_file())

    def test_custom_arabic_folder_names_in_config(self):
        cfg_file = make_layout(self.root / "نسخة 2", prog="برنامج الأرشيف", letters="وارد وصادر", signals="إشارات 2026")
        self.use_config(cfg_file)
        self.cfg = paths.load_config(cfg_file)
        f = self.new_file("correspondence", "أ ب", "ج.pdf")
        att = sv.list_attachments(self.save_with(str(f)))[0]
        self.assertEqual(att.file_path, "أ ب/ج.pdf")
        self.assertEqual(self.opened_path(att), f)

    # 6) مرفق غير موجود
    def test_missing_file_gives_clear_message_and_does_not_launch(self):
        f = self.new_file("correspondence", "سيُحذف.pdf")
        att = sv.list_attachments(self.save_with(str(f)))[0]
        f.unlink()
        with mock.patch.object(sv, "_launch") as launch, self.assertRaises(AppError) as cm:
            sv.open_attachment(att)
        launch.assert_not_called()
        self.assertIn("غير موجود", str(cm.exception))

    def test_tampered_relative_path_is_rejected_on_open_but_display_never_raises(self):
        att = sv.list_attachments(self.save_with(str(self.new_file("correspondence", "ok.pdf"))))[0]
        att.file_path = "../../خارج.pdf"                                            # قيمة مخزنة تالفة (كائن منفصل عن القاعدة)
        with mock.patch.object(sv, "_launch") as launch, self.assertRaises(AppError):
            sv.open_attachment(att)
        launch.assert_not_called()
        self.assertIn("خارج.pdf", sv.attachment_display(att))

    def test_update_attachment_switches_between_store_and_external(self):
        rid = self.save_with(EXT_HTTPS)
        att = sv.list_attachments(rid)[0]
        inside = self.new_file("correspondence", "داخل.pdf")
        sv.update_attachment(att.id, "اسم", "", str(inside))
        att = sv.list_attachments(rid)[0]
        self.assertEqual((att.store, att.file_path), ("correspondence", "داخل.pdf"))
        sv.update_attachment(att.id, "اسم", "", sv.attachment_target(att))          # نفس الرابط الظاهر في نافذة التعديل: لا تغيّر
        att = sv.list_attachments(rid)[0]
        self.assertEqual((att.store, att.file_path), ("correspondence", "داخل.pdf"))
        sv.update_attachment(att.id, "اسم", "", "\\\\srv\\share\\out.pdf")
        att = sv.list_attachments(rid)[0]
        self.assertEqual((att.store, att.file_path), ("", "\\\\srv\\share\\out.pdf"))

    # 8) التصدير والبحث والنسخ الاحتياطي والاستعادة
    def test_export_shows_full_paths_and_search_still_works(self):
        f = self.new_file("correspondence", "تصدير.pdf")
        rid = self.save_with(str(f), number="X1")
        import openpyxl
        wb = openpyxl.load_workbook(reports.export_records(reports.Filters(), "correspondence"))
        cells = {str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value}
        self.assertTrue(any(str(f) in v for v in cells), "المسار الكامل يجب أن يظهر في التصدير لا النسبي")
        self.assertEqual(reports.search_records(reports.Filters(), "correspondence").total, 1)
        self.assertTrue(sv.search("X1"))

    def test_backup_restore_and_archive_keep_relative_values(self):
        f = self.new_file("correspondence", "نسخ.pdf")
        rid = self.save_with(str(f), number="B1")
        folder = sv.backup()
        sv.soft_delete(rid)
        sv.restore_backup(folder)
        att = sv.list_attachments(rid)[0]
        self.assertEqual((att.store, att.file_path), ("correspondence", "نسخ.pdf"))
        archive = sv.export_backup_archive(Path(tempfile.mkdtemp()), include_files=False)
        with zipfile.ZipFile(archive) as z:
            text = z.read("attachments_links.csv").decode("utf-8-sig")
        self.assertIn(str(f), [row["المسار / الرابط"] for row in csv.DictReader(io.StringIO(text))])

    # الإعداد التالف لا يمنع حفظ الروابط الخارجية، ويظهر خطأ واضح عند فتح مرفق محلي
    def test_broken_storage_config_does_not_block_external_links(self):
        f = self.new_file("correspondence", "قبل.pdf")
        att = sv.list_attachments(self.save_with(str(f)))[0]
        self.cfg_file.write_text("{ not json", encoding="utf-8")
        ext = sv.list_attachments(self.save_with(EXT_HTTPS, number="E9"))[0]
        self.assertEqual((ext.store, ext.file_path), ("", EXT_HTTPS))
        with self.assertRaises(AppError):
            sv.open_attachment(att)
        self.assertIn("قبل.pdf", sv.attachment_display(att))                         # العرض لا ينهار
        make_layout(self.root / "توزيع أول")                                           # إصلاح الإعداد
        self.assertEqual(self.opened_path(att), f)


if __name__ == "__main__":
    unittest.main()
