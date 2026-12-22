"""اختبارات app/paths.py: مسارات التخزين النسبية القابلة للنقل. تعمل على مجلدات مؤقتة ولا تلمس بيانات حقيقية.
التشغيل:  python -m unittest tests.test_storage_paths -v   (أو ضمن:  python -m unittest discover -s tests -v)"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import paths  # noqa: E402
from app.paths import StorageConfig  # noqa: E402
from app.security import AppError  # noqa: E402


def cfg_win(legacy=None) -> StorageConfig:
    """إعداد بصيغة ويندوز كنصوص (يعمل على أي نظام لأن المقارنة نصية)."""
    return StorageConfig(
        config_dir="Z:\\توزيع\\البرنامج", distribution_root="Z:\\توزيع",
        stores={"correspondence": "Z:\\توزيع\\مرفقات المكاتبات", "signals": "Z:\\توزيع\\مرفقات الإشارات"},
        legacy_roots=legacy or {"correspondence": (), "signals": ()})


class RelativeUnderTests(unittest.TestCase):
    def test_windows_case_and_separators(self):
        self.assertEqual(paths.relative_under("Z:\\Dist\\Letters", "z:/dist/LETTERS/2026/a.pdf"), ["2026", "a.pdf"])

    def test_unc(self):
        self.assertEqual(paths.relative_under("\\\\srv\\share\\dist", "\\\\SRV\\Share\\dist\\x\\y.pdf"), ["x", "y.pdf"])

    def test_other_drive_or_server_is_not_inside(self):
        self.assertIsNone(paths.relative_under("Z:\\dist", "Y:\\dist\\a.pdf"))
        self.assertIsNone(paths.relative_under("\\\\srv\\share\\dist", "\\\\other\\share\\dist\\a.pdf"))

    def test_root_itself_and_prefix_sibling_are_not_inside(self):
        self.assertIsNone(paths.relative_under("Z:\\dist\\letters", "Z:\\dist\\letters"))
        self.assertIsNone(paths.relative_under("Z:\\dist\\letters", "Z:\\dist\\letters2\\a.pdf"))

    def test_dotdot_escape_is_outside(self):
        self.assertIsNone(paths.relative_under("Z:\\dist\\letters", "Z:\\dist\\letters\\..\\other\\a.pdf"))

    def test_arabic_and_spaces_preserve_original_chars(self):
        root = "Z:\\نقل البرنامج\\مرفقات المكاتبات"
        self.assertEqual(paths.relative_under(root, "z:\\نقل البرنامج\\مرفقات المكاتبات\\2026\\كتاب رقم 5.pdf"),
                         ["2026", "كتاب رقم 5.pdf"])

    def test_unicode_normalization_matches_but_keeps_original(self):
        composed = "Z:\\\u0623حمد\\a"            # أ مركّبة
        decomposed = "Z:\\\u0627\u0654حمد\\a\\file.pdf"   # ا + همزة منفصلة
        self.assertEqual(paths.relative_under(composed, decomposed), ["file.pdf"])

    def test_posix_is_case_sensitive(self):
        self.assertIsNone(paths.relative_under("/a/B", "/a/b/x"))
        self.assertEqual(paths.relative_under("/a/b", "/a/b/x/y"), ["x", "y"])

    def test_urls_and_relative_values_are_never_inside(self):
        self.assertIsNone(paths.relative_under("Z:\\dist", "https://server/dist/a.pdf"))
        self.assertIsNone(paths.relative_under("Z:\\dist", "file:///Z:/dist/a.pdf"))
        self.assertIsNone(paths.relative_under("Z:\\dist", "dist\\a.pdf"))
        self.assertIsNone(paths.relative_under("Z:\\dist", ""))

    def test_illegal_windows_chars_in_remainder(self):
        self.assertIsNone(paths.relative_under("Z:\\dist", "Z:\\dist\\a:b.pdf"))


class ClassifyTests(unittest.TestCase):
    def test_inside_each_store(self):
        c = cfg_win()
        self.assertEqual(paths.classify(c, "Z:\\توزيع\\مرفقات المكاتبات\\2026\\05\\ملف.pdf"),
                         ("correspondence", "2026/05/ملف.pdf"))
        self.assertEqual(paths.classify(c, "z:/توزيع/مرفقات الإشارات/x.pdf"), ("signals", "x.pdf"))

    def test_store_follows_actual_folder_not_record_type(self):
        # الحكم بالمجلد الفعلي فقط: الدالة لا تعرف نوع السجل أصلًا
        self.assertEqual(paths.classify(cfg_win(), "Z:\\توزيع\\مرفقات الإشارات\\a.pdf")[0], "signals")

    def test_outside_and_urls_stay_external(self):
        c = cfg_win()
        self.assertIsNone(paths.classify(c, "Z:\\توزيع\\البرنامج\\a.pdf"))
        self.assertIsNone(paths.classify(c, "Z:\\غير\\ذلك\\a.pdf"))
        self.assertIsNone(paths.classify(c, "\\\\srv\\share\\a.pdf"))
        self.assertIsNone(paths.classify(c, "https://server/a.pdf"))

    def test_nested_stores_choose_deepest(self):
        c = StorageConfig("/d/p", "/d", {"correspondence": "/d/all", "signals": "/d/all/sig"},
                          {"correspondence": (), "signals": ()})
        self.assertEqual(paths.classify(c, "/d/all/sig/a.pdf"), ("signals", "a.pdf"))
        self.assertEqual(paths.classify(c, "/d/all/x/a.pdf"), ("correspondence", "x/a.pdf"))


class LegacyTests(unittest.TestCase):
    def test_declared_legacy_roots_only(self):
        c = cfg_win({"correspondence": ("\\\\old\\share\\letters", "Q:\\letters"), "signals": ("\\\\old\\share\\signals",)})
        self.assertEqual(paths.classify_legacy(c, "\\\\OLD\\share\\letters\\2025\\a.pdf"), ("correspondence", "2025/a.pdf"))
        self.assertEqual(paths.classify_legacy(c, "q:/letters/b.pdf"), ("correspondence", "b.pdf"))
        self.assertEqual(paths.classify_legacy(c, "\\\\old\\share\\signals\\s.pdf"), ("signals", "s.pdf"))
        self.assertIsNone(paths.classify_legacy(c, "\\\\old\\share\\unknown\\a.pdf"))
        self.assertIsNone(paths.classify_legacy(cfg_win(), "\\\\old\\share\\letters\\a.pdf"))   # بلا تصريح: لا ترحيل

    def test_ambiguous_match_is_not_migrated(self):
        c = cfg_win({"correspondence": ("Q:\\shared",), "signals": ("Q:\\shared",)})
        self.assertIsNone(paths.classify_legacy(c, "Q:\\shared\\a.pdf"))


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="paths_test_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def make_layout(self, base: Path, prog="البرنامج", letters="مرفقات المكاتبات", signals="مرفقات الإشارات") -> Path:
        base.mkdir(parents=True, exist_ok=True)
        for name in (prog, letters, signals):
            (base / name).mkdir(exist_ok=True)
        cfg_file = base / prog / paths.CONFIG_NAME
        cfg_file.write_text(json.dumps({"distribution_root": "..", "correspondence_attachments": letters,
                                        "signal_attachments": signals}, ensure_ascii=False), encoding="utf-8")
        return cfg_file

    def test_resolve_and_roundtrip(self):
        cfg_file = self.make_layout(self.tmp / "نسخة أولى")
        cfg = paths.load_config(cfg_file)
        pdf = Path(cfg.stores["correspondence"]) / "2026" / "كتاب 1.pdf"
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(b"x")
        store, rel = paths.classify(cfg, str(pdf))
        self.assertEqual((store, rel), ("correspondence", "2026/كتاب 1.pdf"))
        self.assertEqual(paths.resolve(cfg, store, rel), pdf)
        self.assertTrue(paths.resolve(cfg, store, rel).exists())

    def test_moving_all_three_folders_keeps_attachment_working(self):
        old = self.make_layout(self.tmp / "قرص أ" / "توزيع قديم")
        cfg_old = paths.load_config(old)
        f = Path(cfg_old.stores["signals"]) / "س" / "إشارة 7.pdf"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"x")
        store, rel = paths.classify(cfg_old, str(f))
        moved = self.tmp / "قرص ب مختلف" / "مكان جديد بمسافات"
        shutil.copytree(self.tmp / "قرص أ" / "توزيع قديم", moved)
        cfg_new = paths.load_config(moved / "البرنامج" / paths.CONFIG_NAME)
        target = paths.resolve(cfg_new, store, rel)
        self.assertTrue(target.exists())
        self.assertTrue(str(target).startswith(str(moved)))

    def test_result_does_not_depend_on_cwd(self):
        cfg_file = self.make_layout(self.tmp / "d")
        here = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            a = paths.load_config(cfg_file)
            os.chdir(self.tmp)
            b = paths.load_config(cfg_file)
        finally:
            os.chdir(here)
        self.assertEqual(a, b)

    def test_custom_arabic_names_and_nested_subfolder(self):
        cfg_file = self.make_layout(self.tmp / "d2", prog="برنامج الأرشيف", letters="وارد وصادر", signals="إشارات 2026")
        cfg = paths.load_config(cfg_file)
        self.assertTrue(str(paths.resolve(cfg, "correspondence", "أ/ب.pdf")).endswith(os.path.join("وارد وصادر", "أ", "ب.pdf")))

    def test_invalid_relative_values_rejected(self):
        cfg = paths.load_config(self.make_layout(self.tmp / "d3"))
        for bad in ("", "  ", "../x.pdf", "a/../../x.pdf", "/abs.pdf", "C:x.pdf", "C:/x.pdf", "a//b.pdf", "a/./b.pdf", "a\x00b"):
            with self.subTest(bad=bad), self.assertRaises(AppError):
                paths.resolve(cfg, "correspondence", bad)
        with self.assertRaises(AppError):
            paths.resolve(cfg, "unknown", "a.pdf")

    def test_missing_file_is_not_checked_here(self):
        cfg = paths.load_config(self.make_layout(self.tmp / "d4"))
        self.assertFalse(paths.resolve(cfg, "signals", "غير موجود.pdf").exists())    # فحص الوجود في طبقة الخدمات


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="paths_cfg_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "p").mkdir()
        self.file = self.tmp / "p" / paths.CONFIG_NAME

    def write(self, data):
        self.file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def good(self, **over):
        d = {"distribution_root": "..", "correspondence_attachments": "c", "signal_attachments": "s"}
        d.update(over)
        return d

    def test_loads_and_computes_roots(self):
        self.write(self.good())
        cfg = paths.load_config(self.file)
        self.assertEqual(Path(cfg.distribution_root), self.tmp)
        self.assertEqual(Path(cfg.stores["correspondence"]), self.tmp / "c")
        self.assertEqual(cfg.legacy_roots, {"correspondence": (), "signals": ()})

    def test_bom_and_backslashes_and_quotes_tolerated(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + json.dumps(self.good(correspondence_attachments='"a\\\\b"')).encode())
        cfg = paths.load_config(self.file)
        self.assertEqual(Path(cfg.stores["correspondence"]), self.tmp / "a" / "b")

    def test_distribution_root_empty_or_dot_is_config_dir(self):
        for value in ("", "."):
            self.write(self.good(distribution_root=value))
            self.assertEqual(Path(paths.load_config(self.file).distribution_root), self.tmp / "p")

    def test_validation_errors(self):
        cases = [self.good(correspondence_attachments="Z:\\abs"), self.good(signal_attachments="/abs"),
                 self.good(correspondence_attachments=".."), self.good(correspondence_attachments="../x"),
                 self.good(correspondence_attachments=""), self.good(correspondence_attachments="."),
                 self.good(distribution_root="Z:\\abs"), self.good(signal_attachments="c"),
                 self.good(correspondence_attachments=5), self.good(legacy_roots={"correspondence": ["relative/x"]}),
                 self.good(legacy_roots={"signals": "not-a-list"}), self.good(legacy_roots=[1])]
        for data in cases:
            with self.subTest(data=data):
                self.write(data)
                with self.assertRaises(AppError):
                    paths.load_config(self.file)

    def test_missing_keys_and_bad_json(self):
        self.write({"distribution_root": ".."})
        with self.assertRaises(AppError):
            paths.load_config(self.file)
        self.write({"correspondence_attachments": "c", "signal_attachments": "s"})
        with self.assertRaises(AppError):
            paths.load_config(self.file)
        self.file.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(AppError):
            paths.load_config(self.file)
        self.file.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(AppError):
            paths.load_config(self.file)

    def test_config_dir_must_be_absolute(self):
        with self.assertRaises(AppError):
            paths.build_config("relative/dir", "..", {"correspondence_attachments": "c", "signal_attachments": "s"})

    def test_missing_file_creates_defaults_only_on_request(self):
        with self.assertRaises(AppError):
            paths.load_config(self.file)
        self.assertFalse(self.file.exists())
        cfg = paths.load_config(self.file, create_if_missing=True)
        self.assertTrue(self.file.exists())
        created = json.loads(self.file.read_text(encoding="utf-8"))
        for key in ("distribution_root", "correspondence_attachments", "signal_attachments", "legacy_roots", "_help"):
            self.assertIn(key, created)
        self.assertEqual(paths.load_config(self.file), cfg)         # القيم المُنشأة نفسها تُقرأ بنجاح

    def test_legacy_roots_loaded(self):
        self.write(self.good(legacy_roots={"correspondence": ["\\\\old\\share\\a", " Q:\\a "], "signals": []}))
        cfg = paths.load_config(self.file)
        self.assertEqual(cfg.legacy_roots["correspondence"], ("\\\\old\\share\\a", "Q:\\a"))


if __name__ == "__main__":
    unittest.main()
