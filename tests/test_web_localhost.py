"""اختبارات نسخة الويب المحلية (Localhost 127.0.0.1 — Offline)."""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

# عزل قاعدة البيانات قبل استيراد التطبيق
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["CORRESPONDENCE_DATA_DIR"] = str(Path(_TMP_DIR.name) / "data")

from fastapi.testclient import TestClient  # noqa: E402

from app import database as db, security  # noqa: E402
from web.server import STATIC_DIR, app  # noqa: E402


class TestLocalhostWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app, base_url="http://127.0.0.1:8000")
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        db.engine.dispose()
        try:
            _TMP_DIR.cleanup()
        except OSError:
            pass

    def test_01_offline_assets_and_localhost_guard(self) -> None:
        # 1) رفض أي Host غير محلي
        bad = self.client.get("/api/health", headers={"Host": "evil.example.com"})
        self.assertEqual(bad.status_code, 403)

        # 2) قبول 127.0.0.1 وتقديم الملفات المحلية
        ok = self.client.get("/api/health")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["mode"], "localhost-offline")

        idx = self.client.get("/")
        self.assertEqual(idx.status_code, 200)
        self.assertIn("dir=\"rtl\"", idx.text)

        # 3) التأكد من عدم وجود أي روابط CDN أو إنترنت في HTML/CSS
        html_txt = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css_txt = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"https?://", html_txt))
        self.assertIsNone(re.search(r"https?://", css_txt))

        # 4) خط Cairo المحلي متاح
        font = self.client.get("/resources/fonts/Cairo.ttf")
        self.assertEqual(font.status_code, 200)

    def test_02_first_run_auth_and_session_isolation(self) -> None:
        boot = self.client.get("/api/bootstrap").json()
        self.assertFalse(boot["has_users"])
        self.assertFalse(boot["authenticated"])

        r = self.client.post("/api/auth/first-run", json={
            "username": "admin",
            "full_name": "مدير النظام",
            "password": "password123",
        })
        self.assertEqual(r.status_code, 200, r.text)

        boot2 = self.client.get("/api/bootstrap").json()
        self.assertTrue(boot2["authenticated"])
        self.assertEqual(boot2["user"]["username"], "admin")

        # إنشاء مستخدم مشاهد واختبار عزل الجلسات بين متصفحين مختلفين
        r_u = self.client.post("/api/users", json={
            "username": "viewer1",
            "full_name": "مشاهد 1",
            "password": "password123",
            "role": "viewer",
        })
        self.assertEqual(r_u.status_code, 200, r_u.text)

        with TestClient(app, base_url="http://127.0.0.1:8000") as c2:
            self.assertFalse(c2.get("/api/bootstrap").json()["authenticated"])
            r_login = c2.post("/api/auth/login", json={"username": "viewer1", "password": "password123"})
            self.assertEqual(r_login.status_code, 200)
            self.assertEqual(c2.get("/api/bootstrap").json()["user"]["username"], "viewer1")
            # المشاهد ممنوع من إدارة المستخدمين بينما المدير ما زال مسجلاً في الجلسة الأولى
            self.assertEqual(c2.get("/api/users").status_code, 403)
            self.assertEqual(self.client.get("/api/users").status_code, 200)

    def test_03_correspondence_crud_upload_and_exports(self) -> None:
        # تغيير نطاق العرض إلى جميع البيانات
        self.assertEqual(self.client.post("/api/scope/mode", json={"mode": "all"}).status_code, 200)

        # إضافة جهة
        ent = self.client.post("/api/lookups/entity", json={"name": "هيئة العمليات"})
        self.assertEqual(ent.status_code, 200, ent.text)
        ent_id = ent.json()["id"]

        # رفع مرفق محلي
        up = self.client.post(
            "/api/attachments/upload?kind=correspondence",
            files={"file": ("memo.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
        )
        self.assertEqual(up.status_code, 200, up.text)
        att_info = up.json()

        # إنشاء مكاتبة
        rec = self.client.post("/api/records/correspondence", json={
            "type": "وارد",
            "number": "101/2026",
            "title": "مكاتبة تجريبية للويب المحلي",
            "correspondence_date": "2026-12-20",
            "status": "قيد المتابعة",
            "origin_entity_id": ent_id,
            "new_links": [{"name": att_info["name"], "link": att_info["link"], "description": ""}],
            "removed_ids": [],
        })
        self.assertEqual(rec.status_code, 200, rec.text)
        cid = rec.json()["id"]

        # البحث والقراءة
        lst = self.client.get("/api/records/correspondence?text=101").json()
        self.assertEqual(lst["total"], 1)
        detail = self.client.get(f"/api/records/correspondence/{cid}").json()
        self.assertEqual(len(detail["attachments"]), 1)

        # معاينة المرفق عبر المتصفح
        att_id = detail["attachments"][0]["id"]
        f_resp = self.client.get(f"/api/attachments/correspondence/{att_id}/file")
        self.assertEqual(f_resp.status_code, 200)
        self.assertTrue(f_resp.content.startswith(b"%PDF-1.4"))

        # تصدير Excel
        xl = self.client.get("/api/records/correspondence/export-excel")
        self.assertEqual(xl.status_code, 200)
        self.assertGreater(len(xl.content), 100)

        # لوحة المؤشرات وتقارير الطباعة
        self.assertEqual(self.client.get("/api/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/api/followup").status_code, 200)
        self.assertEqual(self.client.get("/api/followup/report-html").status_code, 200)
        self.assertEqual(self.client.get("/api/crew-report/html?kind=totals").status_code, 200)

        # نسخة احتياطية سريعة ZIP
        bak = self.client.post("/api/backup/quick")
        self.assertEqual(bak.status_code, 200)
        self.assertEqual(bak.content[:2], b"PK")

    def test_04_desktop_security_context_backward_compat(self) -> None:
        # خارج طلب HTTP يعمل security.login / current كالمعتاد لنسخة سطح المكتب
        u = security.CurrentUser(99, "desk", "Desktop", "admin")
        security.login(u)
        self.assertEqual(security.current(), u)
        security.logout()
        self.assertIsNone(security.current())

    def test_05_lan_mode_host_guard(self) -> None:
        # في الوضع الافتراضي (محلي فقط): رفض عناوين LAN الخاصة
        self.assertEqual(self.client.get("/api/health", headers={"Host": "192.168.1.50:8000"}).status_code, 403)

        # عند تفعيل وضع الشبكة المحلية (LAN): قبول العناوين الخاصة وأسماء الأجهزة المحلية ورفض العناوين العامة
        old_val = os.environ.get("CORRESPONDENCE_ALLOW_LAN")
        os.environ["CORRESPONDENCE_ALLOW_LAN"] = "1"
        try:
            for ok_host in ("192.168.1.50:8000", "10.0.0.5:8000", "172.16.0.12:8000", "office-server:8000", "srv.local:8000"):
                resp = self.client.get("/api/health", headers={"Host": ok_host})
                self.assertEqual(resp.status_code, 200, ok_host)
                self.assertEqual(resp.json()["mode"], "lan-offline")
            for bad_host in ("evil.example.com", "8.8.8.8:8000", "1.1.1.1"):
                resp = self.client.get("/api/health", headers={"Host": bad_host})
                self.assertEqual(resp.status_code, 403, bad_host)
        finally:
            if old_val is None:
                os.environ.pop("CORRESPONDENCE_ALLOW_LAN", None)
            else:
                os.environ["CORRESPONDENCE_ALLOW_LAN"] = old_val


if __name__ == "__main__":
    unittest.main()
