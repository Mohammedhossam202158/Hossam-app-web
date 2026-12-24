"""المرحلة 7: جمع تقرير المتابعة من الأنظمة الحالية على قاعدة حقيقية مؤقتة (توزيعات، ردود، عرض، زيارات، طلعات) والتصدير والصلاحيات.
تحتاج: pip install -r requirements.txt   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scopehelper  # noqa: E402

from sqlalchemy import select, text  # noqa: E402

from app import clock, distribution as dist, follow_report as fr, security, services as sv, voyages as vo  # noqa: E402
from app.database import Base, Session  # noqa: E402
from app.security import AppError, PermissionDenied  # noqa: E402

ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]
PW = "secret123"


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


class TestFollowReportCollect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
            s.execute(text("DELETE FROM users WHERE username <> 'admin'"))
        users = Base.metadata.tables["users"]
        with Session() as s:
            has_admin = s.scalars(select(users.c.id).where(users.c.username == "admin")).first() is not None
        if not has_admin:
            sv.create_first_admin("admin", "المدير", PW)
        self.as_user("admin")
        self.b1 = sv.lookup_add("branch", "فرع الملاحة")
        self.p1 = sv.lookup_add("person", "أحمد", self.b1, in_both=True)
        sv.create_user("watcher", "مشاهد", PW, "viewer")
        self.later = clock.now() + timedelta(days=10)                     # بعد مهلة التوزيع وموعد «فورًا»
        # توزيع إلكتروني لم يُطّلع عليه
        self.sig = sv.save(rec(number="S1"), None, ATT, [], "signal", targets={"person": [self.p1], "electronic": True})
        self.as_user("admin")

    def as_user(self, username: str):
        ok, msg = sv.authenticate(username, PW)
        if username == "admin":                              # المدير يرى الكل بالاختيار «عرض جميع البيانات» (الافتراضي ما يخصه)
            from app import viewscope
            viewscope.set_mode("all")
        self.assertTrue(ok, msg)

    def collect(self, **kw):
        kw.setdefault("now", self.later)
        return fr.collect(**kw)

    def test_collect_sources_types_and_counts(self):
        self.as_user("admin")
        grouped = self.collect()["grouped"]
        self.assertEqual(len(grouped["dist"]), 1)                                              # التوزيع الإلكتروني المتأخر
        self.assertEqual(grouped["dist"][0]["number"], "S1")
        self.assertEqual({r["type"] for rows in grouped.values() for r in rows} <= set(fr.TYPES), True)
        for rows in grouped.values():                                                          # كل صف مكتمل الحقول المطلوبة
            for r in rows:
                self.assertTrue(r["record_kind"] and r["subject"] and r["required"] and r["status"])
                if r["type"] != "dist":                                                          # التوزيع الإلكتروني بلا مهلة: لا استحقاق
                    self.assertIsNotNone(r["due_at"])

    def test_type_selection_skips_other_sources(self):
        self.as_user("admin")
        only = self.collect(types={"dist"})["grouped"]
        self.assertEqual({k: len(v) for k, v in only.items() if v}, {"dist": 1})
        self.assertEqual(self.collect(types=set())["grouped"], {k: [] for k in fr.TYPES})

    def test_confirmed_distribution_leaves_the_report(self):
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        self.as_user("u_p1")
        att_id = dist.record_attachments("signal", self.sig)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment("signal", self.sig, att_id)
        dist.confirm_distribution("signal", self.sig, "person", self.p1)
        self.as_user("admin")
        self.assertEqual(self.collect(types={"dist"})["grouped"]["dist"], [])

    def test_period_and_party_filters_and_no_duplicates(self):
        self.as_user("admin")
        all_rows = [r for rows in self.collect()["grouped"].values() for r in rows]
        self.assertEqual(len({r["key"] for r in all_rows}), len(all_rows))                    # لا تكرار
        self.assertEqual(self.collect(party="لا يوجد مثل هذا")["grouped"]["dist"], [])
        self.assertEqual(len(self.collect(party="أحمد", types={"dist"})["grouped"]["dist"]), 1)
        far = date(2000, 1, 1)
        self.assertEqual(sum(fr.summary(self.collect(date_from=far, date_to=far)["grouped"]).values()), 0)

    def test_permissions_scope_and_word_export(self):
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        self.as_user("u_p1")
        own = fr.collect(types={"dist"}, now=self.later)["grouped"]["dist"]
        self.assertEqual([r["number"] for r in own], ["S1"])                                   # المشاهد المرتبط يرى توزيعته فقط
        self.as_user("watcher")
        self.assertEqual(fr.collect(types={"dist"}, now=self.later)["grouped"]["dist"], [])    # غير المرتبط: لا شيء من التوزيعات
        data = self.collect()
        with self.assertRaises(PermissionDenied):
            fr.export_word(data)                                                               # المشاهد يرى ولا يصدّر
        self.as_user("admin")
        path = fr.export_word(self.collect())
        self.assertEqual(path.suffix, ".doc")
        text_ = path.read_text(encoding="utf-8-sig")
        self.assertIn("mso-page-orientation: landscape", text_)
        self.assertIn("S1", text_)
        self.assertTrue(any(a.action == "export" and a.entity == "follow_report_word" for a in sv.list_audit("")))
        with self.assertRaises(AppError):
            fr.export_word(self.collect(types={"voyages"}))                                    # لا ملف فارغ
    def test_voyages_needing_completion_appear_with_missing_items(self):
        cat = sv.lookup_add("voyage_category", "تدريب")
        vid = vo.save_voyage({"name": "طلعة ناقصة", "category_id": cat, "topic": "", "start_at": datetime(2020, 1, 1, 8),
                              "end_at": datetime(2020, 1, 1, 16), "sea_hours": 5.0, "nautical_miles": None})
        self.as_user("admin")
        rows = self.collect(types={"voyages"})["grouped"]["voyages"]
        self.assertEqual([r["subject"] for r in rows], ["طلعة ناقصة (تدريب)"])
        self.assertIn("الأميال البحرية", rows[0]["required"])
        self.assertNotIn("ساعات الإبحار", rows[0]["required"])                                  # الساعات مسجلة
        self.assertGreater(rows[0]["delay"], timedelta(days=365))
        self.assertTrue(vid)


if __name__ == "__main__":
    unittest.main()
