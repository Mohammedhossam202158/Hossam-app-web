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

    def test_06_phase1_parity_workflows_related_attachments_history(self) -> None:
        # تجهيز فرع وشخص وسجلين
        br = self.client.post("/api/lookups/branch", json={"name": "فرع العمليات"})
        self.assertEqual(br.status_code, 200, br.text)
        per = self.client.post("/api/lookups/person", json={"name": "رائد أحمد"})
        self.assertEqual(per.status_code, 200, per.text)
        per_id = per.json()["id"]

        up1 = self.client.post("/api/attachments/upload?kind=correspondence", files={"file": ("a.pdf", b"%PDF-1.4\na", "application/pdf")}).json()
        r1 = self.client.post("/api/records/correspondence", json={
            "type": "وارد",
            "number": "P1-001",
            "title": "مكاتبة المرحلة الأولى",
            "correspondence_date": "2026-12-20",
            "status": "قيد المتابعة",
            "is_copy": True,
            "response_required": True,
            "new_links": [{"name": up1["name"], "link": up1["link"], "description": "أول مرفق"}],
            "removed_ids": [],
        })
        self.assertEqual(r1.status_code, 200, r1.text)
        cid = r1.json()["id"]

        # الفلاتر المتقدمة (is_copy + has_attachments)
        f_res = self.client.get("/api/records/correspondence?is_copy=true&has_attachments=true&sort=number_asc")
        self.assertEqual(f_res.status_code, 200, f_res.text)
        self.assertTrue(any(row["id"] == cid for row in f_res.json()["rows"]))

        # إسناد عرض -> تحديد موعد -> إتمام -> إعادة فتح -> حذف
        asg = self.client.post(f"/api/records/correspondence/{cid}/presentations", json={
            "purpose": "present",
            "target_type": "person",
            "target_ids": [per_id],
        })
        self.assertEqual(asg.status_code, 200, asg.text)
        det = self.client.get(f"/api/records/correspondence/{cid}").json()
        self.assertGreaterEqual(len(det["presentations"]), 1)
        pid = det["presentations"][0]["id"]

        self.assertEqual(self.client.put(f"/api/presentations/{pid}/deadline", json={"deadline": "2026-12-30"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/presentations/{pid}/complete", json={"no_outgoing_note": "تم العرض"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/presentations/{pid}/reopen", json={"reason": "مراجعة"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/presentations/{pid}").status_code, 200)

        # إنشاء رد صادر وربطه تلقائياً
        up_rep = self.client.post("/api/attachments/upload?kind=correspondence", files={"file": ("rep.pdf", b"%PDF-1.4\nrep", "application/pdf")}).json()
        rep = self.client.post(f"/api/records/correspondence/{cid}/reply", json={
            "number": "P1-REP-1",
            "attachments": [{"name": up_rep["name"], "link": up_rep["link"], "description": ""}],
        })
        self.assertEqual(rep.status_code, 200, rep.text)
        rep_id = rep.json()["id"]
        rel = self.client.get(f"/api/records/correspondence/{cid}/related").json()["items"]
        self.assertTrue(any(x["id"] == rep_id for x in rel))

        # فك الربط وإعادة الربط
        self.assertEqual(self.client.delete(f"/api/records/correspondence/{cid}/related/{rep_id}").status_code, 200)
        self.assertEqual(self.client.post(f"/api/records/correspondence/{cid}/related", json={"other_id": rep_id}).status_code, 200)

        # إدارة المرفقات (إضافة + تعديل + حذف)
        up2 = self.client.post("/api/attachments/upload?kind=correspondence", files={"file": ("b.pdf", b"%PDF-1.4\nb", "application/pdf")}).json()
        add_att = self.client.post(f"/api/records/correspondence/{cid}/attachments", json={"name": up2["name"], "link": up2["link"], "description": "وصف"})
        self.assertEqual(add_att.status_code, 200, add_att.text)
        att_id = add_att.json()["id"]
        self.assertEqual(self.client.put(f"/api/attachments/correspondence/{att_id}", json={"name": "مرفق معدل.pdf", "description": "وصف جديد"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/attachments/correspondence/{att_id}").status_code, 200)

        # تعليم وإلغاء شاهدها القائد + سجل التعديلات
        self.assertEqual(self.client.post("/api/records/correspondence/mark-seen", json={"ids": [cid]}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/records/correspondence/{cid}/unmark-seen").status_code, 200)
        hist = self.client.get(f"/api/records/correspondence/{cid}/history")
        self.assertEqual(hist.status_code, 200, hist.text)
        self.assertGreaterEqual(len(hist.json()["items"]), 1)

    def test_07_phase2_dashboard_distribution_timeline_fixed_targets(self) -> None:
        # 1) Dashboard indicators & charts structure
        dash = self.client.get("/api/dashboard")
        self.assertEqual(dash.status_code, 200, dash.text)
        body = dash.json()["dashboard"]
        self.assertIn("indicators", body)
        self.assertIn("charts", body)

        # 2) Fixed targets GET/PUT
        br = self.client.post("/api/lookups/branch", json={"name": "فرع التوزيع الثابت"}).json()
        br_id = br["id"]
        put_ft = self.client.put("/api/distribution/fixed-targets", json={"branch": [br_id], "person": [], "position": []})
        self.assertEqual(put_ft.status_code, 200, put_ft.text)
        get_ft = self.client.get("/api/distribution/fixed-targets")
        self.assertEqual(get_ft.status_code, 200, get_ft.text)
        self.assertIn(br_id, get_ft.json().get("branch", []))

        # 3) Distribution timeline + export Excel
        up = self.client.post("/api/attachments/upload?kind=correspondence", files={"file": ("d.pdf", b"%PDF-1.4\nd", "application/pdf")}).json()
        rec = self.client.post("/api/records/correspondence", json={
            "type": "وارد",
            "number": "P2-DIST-1",
            "title": "مكاتبة توزيع إلكتروني",
            "correspondence_date": "2026-12-20",
            "status": "قيد المتابعة",
            "targets": {"branch": [br_id], "person": [], "position": []},
            "new_links": [{"name": up["name"], "link": up["link"], "description": ""}],
            "removed_ids": [],
        })
        self.assertEqual(rec.status_code, 200, rec.text)
        cid = rec.json()["id"]

        tl = self.client.get(f"/api/distribution/timeline?kind=correspondence&record_id={cid}&target_type=branch&target_id={br_id}")
        self.assertEqual(tl.status_code, 200, tl.text)
        self.assertIn("events", tl.json())

        exp = self.client.get("/api/distribution/export-excel?status=all")
        self.assertEqual(exp.status_code, 200)
        self.assertGreater(len(exp.content), 100)

        # 4) Custom follow-up report parameters
        rep = self.client.get("/api/followup/report-html?types=correspondence,signal")
        self.assertEqual(rep.status_code, 200)

    def test_08_phase3_visits_voyages_crew_stats(self) -> None:
        # 1) تجهيز بيانات الزيارة والطلعة
        comp = self.client.post("/api/lookups/company", json={"name": "شركة بحرية"}).json()
        vt = self.client.post("/api/lookups/visit_type", json={"name": "صيانة دورية"}).json()
        vcat = self.client.post("/api/lookups/voyage_category", json={"name": "تدريب بحري"}).json()
        crew = self.client.post("/api/lookups/voyage_crew", json={"name": "ملازم بحري سامي"}).json()

        up = self.client.post("/api/attachments/upload?kind=correspondence", files={"file": ("rep3.pdf", b"%PDF-1.4\nr3", "application/pdf")}).json()
        rec = self.client.post("/api/records/correspondence", json={
            "type": "صادر",
            "number": "P3-REP-1",
            "title": "تقرير نجاح تجريبي",
            "correspondence_date": "2026-12-20",
            "status": "مغلق",
            "new_links": [{"name": up["name"], "link": up["link"], "description": ""}],
            "removed_ids": [],
        }).json()
        rec_id = rec["id"]

        # 2) الزيارات: إنشاء + تعديل + ربط تقرير نجاح + ربط مكاتبة + فلترة
        v_add = self.client.post("/api/visits", json={
            "company_id": comp["id"],
            "visit_type_id": vt["id"],
            "subject": "زيارة صيانة دورية",
            "is_general": True,
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "notes": "زيارة اختبارية",
        })
        self.assertEqual(v_add.status_code, 200, v_add.text)
        vid = v_add.json()["id"]

        self.assertEqual(self.client.put(f"/api/visits/{vid}", json={
            "company_id": comp["id"],
            "visit_type_id": vt["id"],
            "subject": "زيارة صيانة معدلة",
            "is_general": True,
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "notes": "زيارة معدلة",
        }).status_code, 200)
        self.assertEqual(self.client.post(f"/api/visits/{vid}/links", json={"kind": "correspondence", "record_id": rec_id, "role": "success_report"}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/visits?company_id={comp['id']}&report=has").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/visits/{vid}/links?kind=correspondence&record_id={rec_id}&role=success_report").status_code, 200)

        # 3) الطلعات: إنشاء + بيانات الإبحار + المشاركون + كشف الطاقم + تقرير النجاح + الربط + الإحصاءات + Excel
        voy_add = self.client.post("/api/voyages", json={
            "name": "طلعة اختبارية 1",
            "topic": "مناورة تدريبية",
            "category_id": vcat["id"],
            "start_at": "2026-12-15 08:00:00",
            "end_at": "2026-12-15 16:00:00",
        })
        self.assertEqual(voy_add.status_code, 200, voy_add.text)
        voy_id = voy_add.json()["id"]

        self.assertEqual(self.client.put(f"/api/voyages/{voy_id}/sea-data", json={"sea_hours": 8.0, "nautical_miles": 45.5}).status_code, 200)
        self.assertEqual(self.client.put(f"/api/voyages/{voy_id}/members", json={"person_ids": [crew["id"]]}).status_code, 200)
        self.assertEqual(self.client.put(f"/api/voyages/{voy_id}/crew-list", json={"link": up["link"]}).status_code, 200)
        self.assertEqual(self.client.put(f"/api/voyages/{voy_id}/report", json={"record_id": rec_id}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/voyages/{voy_id}/links", json={"kind": "correspondence", "record_id": rec_id}).status_code, 200)

        det = self.client.get(f"/api/voyages/{voy_id}")
        self.assertEqual(det.status_code, 200, det.text)
        self.assertEqual(len(det.json()["members"]), 1)

        st = self.client.get("/api/voyages/stats?period=all&sort_by=hours")
        self.assertEqual(st.status_code, 200, st.text)
        self.assertIn("ship", st.json())
        self.assertIn("persons", st.json())

        exp = self.client.get("/api/voyages/stats/export-excel?period=all")
        self.assertEqual(exp.status_code, 200)
        self.assertGreater(len(exp.content), 100)

        self.assertEqual(self.client.get(f"/api/crew-report/html?kind=voyage&voyage_id={voy_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/voyages/{voy_id}/links?kind=correspondence&record_id={rec_id}").status_code, 200)

    def test_09_phase4_lookups_positions_audit_export_backup_info(self) -> None:
        # 1) ترتيب القوائم (move) + الأعمال الإضافية والمصرّح لهم
        b1 = self.client.post("/api/lookups/branch", json={"name": "فرع أ"}).json()["id"]
        b2 = self.client.post("/api/lookups/branch", json={"name": "فرع ب"}).json()["id"]
        self.assertEqual(self.client.post(f"/api/lookups/branch/{b2}/move", json={"direction": -1}).status_code, 200)

        p1 = self.client.post("/api/lookups/person", json={"name": "نقيب محمود", "branch_id": b1}).json()["id"]
        pos1 = self.client.post("/api/lookups/position", json={"name": "ضابط أمن"}).json()["id"]

        self.assertEqual(self.client.put(f"/api/lookups/position/{pos1}/holders", json={"person_ids": [p1]}).status_code, 200)
        holders = self.client.get(f"/api/lookups/position/{pos1}/holders")
        self.assertEqual(holders.status_code, 200, holders.text)
        self.assertGreaterEqual(len(holders.json()["holders"]), 1)

        self.assertEqual(self.client.put(f"/api/lookups/person/{p1}/positions", json={"position_ids": [pos1]}).status_code, 200)
        ppos = self.client.get(f"/api/lookups/person/{p1}/positions")
        self.assertEqual(ppos.status_code, 200, ppos.text)
        self.assertIn(pos1, ppos.json()["position_ids"])

        # 2) فلاتر سجل التدقيق + تصدير Excel
        aud = self.client.get("/api/audit?date_from=2026-01-01&limit=50")
        self.assertEqual(aud.status_code, 200, aud.text)
        aexp = self.client.get("/api/audit/export-excel?limit=100")
        self.assertEqual(aexp.status_code, 200)
        self.assertGreater(len(aexp.content), 100)

        # 3) معلومات التخزين والنسخ الاحتياطي + فحص ملف ZIP قبل الاستعادة
        binfo = self.client.get("/api/backup/info")
        self.assertEqual(binfo.status_code, 200, binfo.text)
        self.assertIn("paths", binfo.json())
        self.assertIn("active_web_sessions", binfo.json())

        bak = self.client.post("/api/backup/quick?include_files=false")
        self.assertEqual(bak.status_code, 200)
        insp = self.client.post("/api/backup/inspect", files={"file": ("bak.zip", bak.content, "application/zip")})
        self.assertEqual(insp.status_code, 200, insp.text)


if __name__ == "__main__":
    unittest.main()
