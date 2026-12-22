"""اختبارات المراحل 5-7: الترحيل، الصلاحيات، الرد، المواعيد، اللوحة، البحث، التصدير.
تعمل على قاعدة مؤقتة ولا تلمس بيانات حقيقية.  التشغيل:  python -m unittest discover -s tests -v"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ["CORRESPONDENCE_DATA_DIR"] = str(Path(TMP) / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scopehelper  # noqa: E402

from app import clock, migrations, reports, security, services as sv, visits as vs, voyages as vo, workflow  # noqa: E402
from app.database import ATTACH_DIR, BACKUP_DIR, Base, DB_PATH, Session, engine  # noqa: E402
import shutil  # noqa: E402
from app.security import AppError, CurrentUser, PermissionDenied  # noqa: E402

NOW = lambda: clock.now()  # noqa: E731


def login(role):
    security.login(CurrentUser(1, role, role, role))


ATT = [{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}]      # مرفق إلزامي للسجلات الجديدة


def strip_att(rid, kind="correspondence"):
    """يزيل المرفق الإلزامي الشكلي بعد الإنشاء كي تبقى أعداد المرفقات في الاختبارات القديمة كما صُمّمت."""
    for a in sv.list_attachments(rid, kind):
        if a.file_path == ATT[0]["link"]:
            sv.remove_attachment(a.id, kind)
    return rid


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": NOW() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


_reply_counter = [0]


def reply_to(kind="correspondence"):
    """يسجّل كتابًا صادرًا (الذي يُرد به) ويرجع رقمه الداخلي."""
    _reply_counter[0] += 1
    return strip_att(sv.save(rec("صادر", f"OUT{_reply_counter[0]}"), None, ATT, [], kind), kind)


class Base5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login("admin")

    def mk(self, ctype="وارد", number="1", kind="correspondence", targets=None, tasks=None, **kw):
        return strip_att(sv.save(rec(ctype, number, **kw), None, ATT, [], kind, targets=targets, tasks=tasks), kind)


class TestWorkflowPure(unittest.TestCase):
    def test_calendar_days_include_weekend(self):
        # الجمعة 16 أكتوبر 2026 -> الاثنين 19: 3 أيام تقويمية كاملة (لا تُستثنى الجمعة والسبت)
        d = workflow.fmt_duration(datetime(2026, 10, 19, 12) - datetime(2026, 10, 16, 12))
        self.assertEqual(d, "3 يوم")

    def test_states(self):
        n = datetime(2026, 10, 20, 12)
        self.assertEqual(workflow.evaluate(False, False, None, n).state, "not_required")
        self.assertEqual(workflow.evaluate(True, True, n - timedelta(days=9), n).state, "completed")
        self.assertEqual(workflow.evaluate(True, False, None, n).state, "pending")      # بلا موعد: معلّق فقط
        self.assertEqual(workflow.evaluate(True, False, n + timedelta(days=9), n).state, "pending")
        self.assertEqual(workflow.evaluate(True, False, n + timedelta(hours=5), n).state, "due_soon")
        self.assertEqual(workflow.evaluate(True, False, n - timedelta(seconds=1), n).state, "overdue")

    def test_immediate_overdue_from_receipt(self):
        n = datetime(2026, 10, 20, 12)
        ev = workflow.response_eval(True, "pending", True, None, n - timedelta(hours=30), n, n)
        self.assertEqual(ev.state, "overdue")
        self.assertEqual(workflow.fmt_duration(ev.overdue_by), "1 يوم و6 ساعة")

    def test_task_deadline_overrides_record(self):
        n = datetime(2026, 10, 20, 12)
        ev = workflow.task_eval("pending", n + timedelta(days=9), False, n - timedelta(days=5), None, n, n)
        self.assertEqual(ev.state, "pending")
        self.assertEqual(ev.source, "task")


class TestMigration(unittest.TestCase):
    def test_v1_database_keeps_all_data(self):
        d = Path(tempfile.mkdtemp()) / "old.db"
        conn = sqlite3.connect(d)
        conn.executescript("""
            CREATE TABLE correspondence (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(10), number VARCHAR(50),
              code VARCHAR(50) DEFAULT '', date DATE, title VARCHAR(300), subject TEXT DEFAULT '', department VARCHAR(120) DEFAULT '',
              party VARCHAR(200) DEFAULT '', status VARCHAR(30) DEFAULT 'جديدة', importance VARCHAR(30) DEFAULT 'عادية',
              confidentiality VARCHAR(30) DEFAULT 'عادية', employee VARCHAR(120) DEFAULT '', notes TEXT DEFAULT '',
              is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME);
            CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, correspondence_id INTEGER, file_name VARCHAR(300),
              file_path VARCHAR(500), created_at DATETIME);
            CREATE TABLE options (id INTEGER PRIMARY KEY AUTOINCREMENT, kind VARCHAR(20), value VARCHAR(200));
            INSERT INTO correspondence (id,type,number,date,title,department,party) VALUES (7,'وارد','55','2025-01-02','قديمة','قسم أ','جهة أ');
            INSERT INTO attachments (correspondence_id,file_name,file_path) VALUES (7,'ملف','2025/a.pdf');
        """)
        conn.commit(); conn.close()
        backup = migrations.run(d, Path(tempfile.mkdtemp()))
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        row = conn.execute("SELECT id, number, title, response_required, response_status, presentation_required FROM correspondence").fetchone()
        self.assertEqual(row, (7, "55", "قديمة", 0, "pending", 0))
        self.assertEqual(conn.execute("SELECT file_path, kind FROM attachments").fetchone(), ("2025/a.pdf", "file"))
        self.assertEqual(conn.execute("SELECT name FROM departments").fetchone()[0], "قسم أ")
        conn.close()


class TestMigrationV7(unittest.TestCase):
    def test_v6_with_presentations_keeps_everything(self):
        """قاعدة بالنسخة 6 فيها قسم ومهمة عرض: بعد الترحيل 7 تبقى كلها، ويصبح القسم القديم قسمًا من أقسام السجل."""
        d = Path(tempfile.mkdtemp()) / "v6.db"
        conn = sqlite3.connect(d, isolation_level=None)
        conn.executescript("""
            CREATE TABLE correspondence (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(10), number VARCHAR(50),
              code VARCHAR(50) DEFAULT '', date DATE, title VARCHAR(300), subject TEXT DEFAULT '', department VARCHAR(120) DEFAULT '',
              party VARCHAR(200) DEFAULT '', status VARCHAR(30) DEFAULT 'جديدة', importance VARCHAR(30) DEFAULT 'عادية',
              confidentiality VARCHAR(30) DEFAULT 'عادية', employee VARCHAR(120) DEFAULT '', notes TEXT DEFAULT '',
              is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME);
            CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, correspondence_id INTEGER, file_name VARCHAR(300),
              file_path VARCHAR(500), created_at DATETIME);
            CREATE TABLE options (id INTEGER PRIMARY KEY AUTOINCREMENT, kind VARCHAR(20), value VARCHAR(200));
            INSERT INTO correspondence (id,type,number,date,title,department,party) VALUES (3,'وارد','9','2025-02-02','قديمة','قسم س','جهة');
        """)
        conn.execute("BEGIN")
        for step in range(1, 7):
            for st in migrations.STEPS.get(step, []):
                conn.execute(st)
        conn.execute("INSERT INTO branches (name, is_active) VALUES ('فرع قديم', 1)")
        conn.execute("INSERT INTO presentations (kind, record_id, target_type, target_id, status, assigned_at, assigned_by, completed_by, notes) "
                     "VALUES ('correspondence', 3, 'branch', 1, 'completed', '2025-03-01 10:00:00', 'admin', 'admin', 'ملاحظة')")
        conn.execute("PRAGMA user_version = 6")
        conn.execute("COMMIT"); conn.close()
        self.assertIsNotNone(migrations.run(d, Path(tempfile.mkdtemp())))
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        row = conn.execute("SELECT purpose, target_type, status, completed_by, notes FROM presentations").fetchone()
        self.assertEqual(row, ("present", "branch", "completed", "admin", "ملاحظة"))        # المهمة القديمة كما هي
        dep_id = conn.execute("SELECT department_id FROM correspondence WHERE id=3").fetchone()[0]
        self.assertEqual(conn.execute("SELECT target_type, target_id FROM record_targets WHERE record_id=3").fetchone(),
                         ("department", dep_id))
        self.assertIsNone(conn.execute("SELECT branch_id FROM departments").fetchone()[0])  # الأقسام القديمة بلا فرع
        self.assertEqual(conn.execute("SELECT seen_by_co, seen_by FROM correspondence WHERE id=3").fetchone(), (1, "(قبل التحديث)"))
        # القيد الجديد يسمح بنفس الفرع للعرض وللرد معًا
        conn.execute("INSERT INTO presentations (kind, record_id, purpose, target_type, target_id, assigned_at) "
                     "VALUES ('correspondence', 3, 'response', 'branch', 1, '2025-03-02 10:00:00')")
        conn.close()


class TestPermissions(Base5):
    def test_editor_marks_reply_only_admin_does_presentation_and_reopen(self):
        b = sv.lookup_add("branch", "ف1")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b]}, "present": {"branch": [b]}})
        reply_task = sv.list_presentations(rid, purpose="response")[0]["id"]
        present_task = sv.list_presentations(rid, purpose="present")[0]["id"]
        out = reply_to()
        login("viewer")
        with self.assertRaises(PermissionDenied):
            sv.complete_presentation(reply_task, out)
        with self.assertRaises(PermissionDenied):
            sv.complete_presentation(present_task)
        login("editor")
        with self.assertRaises(PermissionDenied):
            sv.complete_presentation(present_task)                 # اعتماد العرض: للمدير فقط
        with self.assertRaises(PermissionDenied):
            sv.reopen_presentation(reply_task, "x")                # إعادة الفتح: للمدير فقط
        with self.assertRaises(PermissionDenied):
            sv.soft_delete(rid)
        sv.complete_presentation(reply_task, out)                  # «تم الرد» للمحرر مسموح (برقم الصادر)
        self.assertEqual(sv.get(rid).response_status, "issued")
        login("viewer")
        with self.assertRaises(PermissionDenied):
            self.mk(number="x")

    def test_password_hashed(self):
        h = security.hash_password("secret123")
        self.assertNotIn("secret123", h)
        self.assertTrue(security.verify_password("secret123", h))


class TestResponseTasks(Base5):
    def test_reply_number_required_and_links_records(self):
        b = sv.lookup_add("branch", "فرع الرد")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b]}})
        tid = sv.list_presentations(rid, purpose="response")[0]["id"]
        with self.assertRaises(AppError):
            sv.complete_presentation(tid)                      # بلا رقم الصادر: مرفوض
        with self.assertRaises(AppError):
            sv.complete_presentation(tid, rid)                 # ليس صادرًا: مرفوض
        out = reply_to()
        sv.complete_presentation(tid, out)
        t = sv.list_presentations(rid, purpose="response")[0]
        self.assertEqual((t["status"], t["reply_id"]), ("completed", out))
        self.assertEqual([r.id for r in sv.related_records(rid)], [out])         # ارتبط الوارد بالصادر تلقائيًا
        self.assertEqual([r.id for r in sv.related_records(out)], [rid])         # ويظهر في الاتجاهين
        self.assertEqual(sv.get(rid).response_status, "issued")
        sv.reopen_presentation(tid, "خطأ")
        t = sv.list_presentations(rid, purpose="response")[0]
        self.assertEqual((t["status"], t["reply_id"]), ("pending", None))
        self.assertIsNotNone(sv.get(out))                                          # الصادر لم يُحذف

    def test_quick_reply_record(self):
        e = sv.lookup_add("entity", "الجهة الأصلية")
        rid = self.mk(origin_entity_id=e, response_required=True)
        out = strip_att(sv.create_reply_record(rid, "555", attachments=ATT))
        o = sv.get(out)
        self.assertEqual((o.type, o.number, o.recipient_entity_id), ("صادر", "555", e))

    def test_each_responsible_party_marked_separately(self):
        b = sv.lookup_add("branch", "فرع الرد"); d = sv.lookup_add("department", "قسم الرد", b)
        p = sv.lookup_add("person", "ضابط الرد", in_both=True)
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b], "department": [d], "person": [p]}})
        tasks = sv.list_presentations(rid, purpose="response")
        self.assertEqual(len(tasks), 3)
        self.assertEqual(sv.get(rid).response_status, "pending")
        by = {t["target_type"]: t["id"] for t in tasks}
        sv.complete_presentation(by["branch"], reply_to())
        self.assertEqual(sv.get(rid).response_status, "pending")          # الباقي لم يرد
        res = reports.search_records(reports.Filters(), "correspondence")
        self.assertIn("فرع الرد ✔", res.wf[rid].responsible)
        self.assertIn("قسم الرد ⏳", res.wf[rid].responsible)
        sv.complete_presentation(by["department"], reply_to()); sv.complete_presentation(by["person"], reply_to())
        r = sv.get(rid)
        self.assertEqual((r.response_status, r.response_completed_by), ("issued", "admin"))
        sv.reopen_presentation(by["person"], "خطأ")
        self.assertEqual(sv.get(rid).response_status, "pending")

    def test_new_responder_does_not_reset_done(self):
        b1 = sv.lookup_add("branch", "ب1"); b2 = sv.lookup_add("branch", "ب2")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b1]}})
        sv.complete_presentation(sv.list_presentations(rid, purpose="response")[0]["id"], reply_to())
        self.assertEqual(sv.get(rid).response_status, "issued")
        sv.save(rec(number="1", response_required=True), rid, [], [], tasks={"response": {"branch": [b1, b2]}})
        st = {t["name"]: t["status"] for t in sv.list_presentations(rid, purpose="response")}
        self.assertEqual(st, {"ب1": "completed", "ب2": "pending"})
        self.assertEqual(sv.get(rid).response_status, "pending")

    def test_pending_unselected_removed_completed_kept(self):
        b1 = sv.lookup_add("branch", "ب1"); b2 = sv.lookup_add("branch", "ب2")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b1, b2]}})
        first = [t for t in sv.list_presentations(rid, purpose="response") if t["name"] == "ب1"][0]
        sv.complete_presentation(first["id"], reply_to())
        sv.save(rec(number="1", response_required=True), rid, [], [], tasks={"response": {"branch": []}})
        left = sv.list_presentations(rid, purpose="response")
        self.assertEqual([t["name"] for t in left], ["ب1"])                  # المنجز يبقى، غير المنجز يُزال

    def test_not_required_rejects_cancel_when_done(self):
        b = sv.lookup_add("branch", "ب")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b]}})
        sv.complete_presentation(sv.list_presentations(rid, purpose="response")[0]["id"], reply_to())
        with self.assertRaises(AppError):
            sv.save(rec(number="1", response_required=False), rid, [], [], tasks={"response": {}})

    def test_editor_cannot_set_status_via_save(self):
        rid = self.mk(response_required=True)
        login("editor")
        sv.save(rec(number="1", response_required=True, response_status="issued"), rid, [], [])
        self.assertEqual(sv.get(rid).response_status, "pending")

    def test_signals_follow_same_rules(self):
        b = sv.lookup_add("branch", "ب")
        rid = self.mk(kind="signal", response_required=True, tasks={"response": {"branch": [b]}})
        tid = sv.list_presentations(rid, "signal", "response")[0]["id"]
        with self.assertRaises(AppError):
            sv.complete_presentation(tid)
        sv.complete_presentation(tid, reply_to("signal"))
        self.assertEqual(sv.get(rid, "signal").response_status, "issued")


class TestTargets(Base5):
    def test_multi_branch_department_officer_and_hierarchy(self):
        b1 = sv.lookup_add("branch", "فرع 1"); b2 = sv.lookup_add("branch", "فرع 2")
        d1 = sv.lookup_add("department", "قسم أ", b1); d2 = sv.lookup_add("department", "قسم ب", b2)
        p = sv.lookup_add("person", "ضابط 1", b1, d1, in_both=True)
        self.assertEqual({d.name: d.branch_id for d in sv.lookup_list("department")}, {"قسم أ": b1, "قسم ب": b2})
        rid = self.mk(targets={"branch": [b1, b2], "department": [d1, d2], "person": [p]})
        self.assertEqual(sv.get_targets(rid), {"branch": [b1, b2], "department": [d1, d2], "person": [p]})
        r = sv.get(rid)
        self.assertEqual(r.department, "قسم أ، قسم ب")
        self.assertEqual(r.department_id, d1)
        # البحث بأي فرع/قسم/ضابط مرتبط
        for f in (reports.Filters(branch_id=b2), reports.Filters(department_id=d2), reports.Filters(person_id=p)):
            self.assertEqual(reports.search_records(f, "correspondence").total, 1)
        self.assertEqual(reports.search_records(reports.Filters(branch_id=999), "correspondence").total, 0)
        # تعديل الاختيار
        sv.save(rec(number="1"), rid, [], [], targets={"branch": [b1], "department": [], "person": []})
        self.assertEqual(sv.get(rid).department, "")
        self.assertEqual(sv.get_targets(rid)["branch"], [b1])

    def test_rename_department_updates_text(self):
        d = sv.lookup_add("department", "قسم قديم")
        rid = self.mk(targets={"department": [d]})
        sv.lookup_update("department", d, "قسم جديد")
        self.assertEqual(sv.get(rid).department, "قسم جديد")

    def test_inactive_target_rejected_but_kept(self):
        b = sv.lookup_add("branch", "ب")
        rid = self.mk(targets={"branch": [b]})
        sv.lookup_set_active("branch", b, False)
        sv.save(rec(number="1", title="جديد"), rid, [], [], targets={"branch": [b]})      # الموجود لا يُرفض
        with self.assertRaises(AppError):
            self.mk(number="2", targets={"branch": [b]})

    def test_outgoing_can_have_targets_but_not_tasks(self):
        b = sv.lookup_add("branch", "ب")
        rid = self.mk("صادر", "O1", targets={"branch": [b]})
        self.assertEqual(sv.get_targets(rid)["branch"], [b])
        with self.assertRaises(AppError):
            self.mk("صادر", "O2", tasks={"present": {"branch": [b]}})


class TestDeadlinesAndSearch(Base5):
    def test_states_in_search(self):
        old = NOW() - timedelta(hours=50)
        a = self.mk(number="A", response_required=True, response_immediate=True, received_at=old)
        b = self.mk(number="B", response_required=True, response_deadline=NOW() + timedelta(days=10))
        c = self.mk(number="C", response_required=True)                         # بلا موعد
        d = self.mk(number="D")                                                 # لا يتطلب رد
        res = reports.search_records(reports.Filters(), "correspondence")
        st = {r.number: res.wf[r.id].response.state for r in res.rows}
        self.assertEqual(st, {"A": "overdue", "B": "pending", "C": "pending", "D": "not_required"})
        over = reports.search_records(reports.Filters(response_status="overdue"), "correspondence")
        self.assertEqual([r.number for r in over.rows], ["A"])
        self.assertEqual(reports.search_records(reports.Filters(overdue=True), "correspondence").total, 1)
        bb = sv.lookup_add("branch", "فرع")
        sv.assign_presentation(a, "branch", [bb], "correspondence", "response")
        sv.complete_presentation(sv.list_presentations(a, purpose="response")[0]["id"], reply_to())   # المكتمل يخرج من المتأخر
        self.assertEqual(reports.search_records(reports.Filters(overdue=True), "correspondence").total, 0)

    def test_arabic_normalized_search_and_pagination(self):
        eid = sv.lookup_add("entity", "إدارة الشؤون")
        self.mk(number="10", title="طلب إحاطة", origin_entity_id=eid)
        for i in range(25):
            self.mk(number=f"P{i}")
        self.assertEqual(reports.search_records(reports.Filters(text="احاطه"), "correspondence").total, 1)
        self.assertEqual(reports.search_records(reports.Filters(text="ادارة الشؤون"), "correspondence").total, 1)  # بحث باسم الجهة
        page = reports.search_records(reports.Filters(), "correspondence", limit=10, offset=20)
        self.assertEqual((len(page.rows), page.total), (6, 26))

    def test_duplicates_warn(self):
        self.mk(number="77")
        self.assertEqual(len(sv.find_duplicates("وارد", "77")), 1)
        self.assertEqual(len(sv.find_duplicates("صادر", "77")), 0)


class TestPresentationAndDashboard(Base5):
    def setUp(self):
        super().setUp()
        scopehelper.see_all(self)

    def test_new_assignment_does_not_reset_and_counts_separate(self):
        branches = [sv.lookup_add("branch", f"فرع{i}") for i in range(5)]
        rid = self.mk(number="D1", received_at=NOW() - timedelta(days=3), presentation_required=True,
                      presentation_immediate=True)
        sv.assign_presentation(rid, "branch", branches[:2])
        first = sv.list_presentations(rid)[0]["id"]
        sv.complete_presentation(first)
        sv.assign_presentation(rid, "branch", branches[2:])
        tasks = sv.list_presentations(rid)
        self.assertEqual([t["status"] for t in tasks].count("completed"), 1)
        self.assertEqual(len(tasks), 5)
        dash = reports.dashboard(reports.Filters())["indicators"]
        self.assertEqual(len(dash["correspondence_وارد"]["items"]), 1)         # سجل واحد
        total_tasks = len(dash["task_done"]["items"]) + len(dash["task_pending"]["items"])
        self.assertEqual(total_tasks, 5)                                         # وخمس مهام
        self.assertEqual(len(dash["task_pending"]["items"]), 4)                  # 1 تم + 4 بانتظار
        self.assertEqual(len(dash["rec_wait_branch"]["items"]), 1)

    def test_person_and_branch_independent_and_override(self):
        b = sv.lookup_add("branch", "ف"); p = sv.lookup_add("person", "ش", in_both=True)
        rid = self.mk(number="D2", received_at=NOW() - timedelta(days=3), presentation_required=True,
                      presentation_immediate=True)
        sv.assign_presentation(rid, "branch", [b]); sv.assign_presentation(rid, "person", [p])
        t = {x["target_type"]: x for x in sv.list_presentations(rid)}
        sv.set_presentation_deadline(t["person"]["id"], clock.now().date() + timedelta(days=20))   # موعد خاص يتغلب على «فورًا»
        sv.complete_presentation(t["branch"]["id"])
        tasks = {x["target_type"]: x for x in reports.search_records(reports.Filters(), "correspondence").wf[rid].tasks}
        self.assertEqual(tasks["branch"]["status"], "completed")
        self.assertEqual(tasks["person"]["status"], "pending")
        self.assertEqual(tasks["person"]["eval"].state, "pending")

    def test_branch_filter_and_pending_center(self):
        b1 = sv.lookup_add("branch", "ب1"); b2 = sv.lookup_add("branch", "ب2")
        r1 = self.mk(number="R1", presentation_required=True); r2 = self.mk(number="R2", presentation_required=True)
        sv.assign_presentation(r1, "branch", [b1]); sv.assign_presentation(r2, "branch", [b2])
        got = reports.search_records(reports.Filters(branch_id=b1), "correspondence")
        self.assertEqual([r.number for r in got.rows], ["R1"])
        rows = reports.pending_actions(reports.Filters(branch_id=b1))
        self.assertEqual([x["number"] for x in rows], ["R1"])
        self.assertEqual(rows[0]["state"], "pending")                            # بلا موعد: يظهر معلّقًا ولا يُخترع له موعد
        self.assertTrue(rows[0]["overdue"] is not None)

    def test_completed_tasks_listed_separately(self):
        b = sv.lookup_add("branch", "ب")
        r1 = self.mk(number="D1", response_required=True, tasks={"response": {"branch": [b]}})
        r2 = self.mk(number="D2", presentation_required=True)
        sv.assign_presentation(r2, "branch", [b])
        pending, done = reports.follow_up(reports.Filters())
        self.assertEqual({x["number"] for x in pending}, {"D1", "D2"})
        self.assertEqual(done, [])
        sv.complete_presentation(sv.list_presentations(r1, purpose="response")[0]["id"], None, "هاتفيًا")   # رد
        sv.complete_presentation(sv.list_presentations(r2, purpose="present")[0]["id"])                    # عرض
        pending, done = reports.follow_up(reports.Filters())
        self.assertEqual(pending, [])                                                  # لا تبقى مفتوحة
        self.assertEqual({x["number"] for x in done}, {"D1", "D2"})                    # وتظهر منجزة للمراجعة
        by_num = {x["number"]: x for x in done}
        self.assertEqual(by_num["D1"]["category"], "رد من فرع")
        self.assertIn("هاتفيًا", by_num["D1"]["how"])
        self.assertEqual(by_num["D2"]["category"], "عرض على فرع")
        self.assertTrue(by_num["D2"]["completed_by"] and by_num["D2"]["completed_at"])
        self.assertEqual({x["number"] for x in reports.follow_up(reports.Filters(branch_id=b))[1]}, {"D1", "D2"})   # الفلاتر تسري على المنجز
        self.assertEqual(reports.follow_up(reports.Filters(branch_id=sv.lookup_add("branch", "آخر")))[1], [])
        sv.reopen_presentation(sv.list_presentations(r2, purpose="present")[0]["id"], "سبب")                # إعادة الفتح تُرجعها للمفتوحة
        pending, done = reports.follow_up(reports.Filters())
        self.assertEqual({x["number"] for x in pending}, {"D2"})
        self.assertEqual({x["number"] for x in done}, {"D1"})

    def test_unassigned_required_presentation_listed(self):
        self.mk(number="U1", presentation_required=True)
        cats = [x["category"] for x in reports.pending_actions(reports.Filters())]
        self.assertIn("العرض لم يُسند", cats)

    def test_not_required_never_overdue(self):
        self.mk(number="N1", response_required=False, response_immediate=True, received_at=NOW() - timedelta(days=30))
        d = reports.dashboard(reports.Filters())["indicators"]
        self.assertEqual(len(d["resp_pending"]["items"]), 0)
        self.assertEqual(len(d["resp_required"]["items"]), 0)

    def test_dashboard_filters_and_kinds(self):
        self.mk(number="C1"); self.mk(number="S1", kind="signal"); self.mk("صادر", "S2", kind="signal")
        d = reports.dashboard(reports.Filters(kind="signal"))["indicators"]
        self.assertEqual((len(d["signal_وارد"]["items"]), len(d["signal_صادر"]["items"]), len(d["correspondence_وارد"]["items"])), (1, 1, 0))


class TestExport(Base5):
    def test_export_filtered_all_rows_rtl(self):
        for i in range(130):
            self.mk(number=f"E{i}")
        path = reports.export_records(reports.Filters(), "correspondence")
        import openpyxl
        wb = openpyxl.load_workbook(path)
        ws = wb["المكاتبات"]
        self.assertEqual(ws.max_row, 131)                    # كل النتائج وليس صفحة واحدة
        self.assertTrue(ws.sheet_view.rightToLeft)
        headers = [c.value for c in ws[1]]
        self.assertNotIn("password_hash", headers)

    def test_viewer_cannot_export(self):
        login("viewer")
        with self.assertRaises(PermissionDenied):
            reports.export_records(reports.Filters(), "correspondence")


class TestBackupRestore(Base5):
    def test_backup_restore_keeps_phase5_data(self):
        rid = self.mk(number="B1", response_required=True, response_deadline=NOW() + timedelta(days=4))
        folder = sv.backup()
        self.assertTrue((folder / "correspondence.db").exists())
        sv.soft_delete(rid)
        self.assertEqual(reports.search_records(reports.Filters(), "correspondence").total, 0)
        safety = sv.restore_backup(folder)
        self.assertTrue(safety.exists())                  # نسخة أمان قبل الاستعادة
        res = reports.search_records(reports.Filters(), "correspondence")
        self.assertEqual(res.total, 1)
        self.assertEqual(res.wf[rid].response.state, "pending")


class TestAuditNoSecrets(Base5):
    def test_audit_has_no_passwords(self):
        sv.create_user("editor1", "م", "pass1234", "editor")
        sv.reset_password(sv.list_users()[-1].id, "newpass99")
        blob = " ".join((a.details or "") for a in sv.list_audit(""))
        self.assertNotIn("pass1234", blob)
        self.assertNotIn("newpass99", blob)



class TestSearchAndSort(Base5):
    def test_fuzzy_search_finds_typos_and_ranks_exact_first(self):
        self.mk(number="1", title="طلب إحاطة عاجل")
        self.mk(number="2", title="تقرير الموقف الشهري")
        res = reports.search_records(reports.Filters(text="احاطه"), "correspondence")
        self.assertEqual([r.number for r in res.rows], ["1"])
        res = reports.search_records(reports.Filters(text="احطه"), "correspondence")      # حرف ناقص
        self.assertEqual([r.number for r in res.rows], ["1"])
        self.assertEqual(res.approx, 1)
        res = reports.search_records(reports.Filters(text="الموقيف"), "correspondence")   # حرف زائد
        self.assertEqual([r.number for r in res.rows], ["2"])
        res = reports.search_records(reports.Filters(text="تقرر الموقف"), "correspondence")
        self.assertEqual([r.number for r in res.rows], ["2"])
        self.assertEqual(reports.search_records(reports.Filters(text="3"), "correspondence").total, 0)   # الأرقام حرفية فقط

    def test_number_search_and_exact_before_approx(self):
        self.mk(number="123/2026", title="موضوع")
        self.mk(number="9", title="قرار")
        self.mk(number="10", title="قررا")
        res = reports.search_records(reports.Filters(text="قرار"), "correspondence")
        self.assertEqual(res.rows[0].number, "9")                                         # الدقيق قبل التقريبي
        self.assertEqual(reports.search_records(reports.Filters(text="123/2026"), "correspondence").total, 1)

    def test_sort_any_column_both_directions_across_pages(self):
        for n in ("10", "9", "2", "100", "1"):
            self.mk(number=n, title=f"ع{n}")
        asc = [r.number for r in reports.search_records(reports.Filters(), "correspondence", "number_asc", 100).rows]
        self.assertEqual(asc, ["1", "2", "9", "10", "100"])                               # ترتيب طبيعي لا نصي
        desc = [r.number for r in reports.search_records(reports.Filters(), "correspondence", "number_desc", 100).rows]
        self.assertEqual(desc, ["100", "10", "9", "2", "1"])
        page2 = reports.search_records(reports.Filters(), "correspondence", "number_asc", 2, 2)
        self.assertEqual([r.number for r in page2.rows], ["9", "10"])                     # الترتيب عبر الصفحات
        for key in ("id", "type", "date", "title", "department", "from", "to", "importance", "attachments", "links",
                    "branches", "intended", "present", "response"):
            for d in ("asc", "desc"):
                self.assertEqual(reports.search_records(reports.Filters(), "correspondence", f"{key}_{d}").total, 5)


class TestConcurrencyAndLocking(Base5):
    def test_optimistic_lock_blocks_lost_update(self):
        rid = self.mk(number="L1")
        opened_at = sv.get(rid).updated_at
        sv.save(rec(number="L1", title="تعديل المستخدم الأول"), rid, [], [], expected_updated_at=opened_at)
        with self.assertRaises(AppError):                                       # المستخدم الثاني فتحها قبل التعديل
            sv.save(rec(number="L1", title="تعديل المستخدم الثاني"), rid, [], [], expected_updated_at=opened_at)
        self.assertEqual(sv.get(rid).title, "تعديل المستخدم الأول")
        sv.save(rec(number="L1", title="ثالث"), rid, [], [], expected_updated_at=sv.get(rid).updated_at)

    def test_many_processes_write_at_once_no_lock_errors(self):
        """4 برامج منفصلة (كأنها 4 مستخدمين على نفس الجهاز/السيرفر) تكتب 25 سجلًا لكل منها في نفس القاعدة."""
        import subprocess, textwrap
        code = textwrap.dedent(f"""
            import os, sys
            os.environ["CORRESPONDENCE_DATA_DIR"] = {os.environ["CORRESPONDENCE_DATA_DIR"]!r}
            sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})
            from datetime import date
            from app import clock, security, services as sv
            from app.security import CurrentUser
            security.login(CurrentUser(1, "admin", "admin", "admin"))
            who = sys.argv[1]
            for i in range(25):
                sv.save({{"type": "وارد", "number": f"P{{who}}-{{i}}", "date": clock.now().date(), "title": "t"}}, None, [{{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}}], [])
            print("done")
        """)
        procs = [subprocess.Popen([sys.executable, "-c", code, str(n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for n in range(4)]
        outs = [p.communicate(timeout=120) for p in procs]
        for (out, err), p in zip(outs, procs):
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(reports.search_records(reports.Filters(), "correspondence", limit=None).total, 100)

    def test_sessions_and_restore_guard(self):
        sv.session_start()
        self.assertEqual(len(sv.active_sessions()), 1)
        with Session() as s, s.begin():                        # مستخدم آخر متصل
            from app.database import AppSession
            s.add(AppSession(token="other", username="ahmed", host="PC2", pid=1))
        self.assertEqual([r.username for r in sv.active_sessions(include_me=False)], ["ahmed"])
        folder = sv.export_backup_archive(Path(TMP) / "x.zip", include_files=False)
        with self.assertRaises(AppError):
            sv.restore_from_archive(folder)                    # يوجد مستخدم آخر متصل
        sv.session_end()
        with Session() as s, s.begin():
            from app.database import AppSession
            s.query(AppSession).delete()

    def test_storage_info(self):
        info = sv.storage_info()
        self.assertIn(info["journal_mode"], ("wal", "delete"))
        self.assertFalse(info["network"])


class TestBackupArchive(Base5):
    def test_export_and_restore_everything_including_links_and_fresh_install(self):
        e = sv.lookup_add("entity", "جهة"); b = sv.lookup_add("branch", "فرع")
        rid = self.mk(number="B1", origin_entity_id=e, response_required=True, tasks={"response": {"branch": [b]}})
        sv.add_attachment(rid, "ملف", "https://server/share/a.pdf", "وصف")
        out = reply_to()
        sv.complete_presentation(sv.list_presentations(rid, purpose="response")[0]["id"], out)
        (ATTACH_DIR / "2026").mkdir(parents=True, exist_ok=True)
        (ATTACH_DIR / "2026" / "legacy.pdf").write_bytes(b"%PDF legacy")
        dest_dir = Path(tempfile.mkdtemp())
        archive = sv.export_backup_archive(dest_dir)                        # مجلد => اسم تلقائي بالتاريخ
        self.assertTrue(archive.name.startswith("CorrespondenceBackup_") and archive.suffix == ".zip")
        manifest = sv.inspect_backup_archive(archive)
        self.assertEqual(manifest["records"]["correspondence"], 2)           # الوارد + الصادر
        self.assertTrue(manifest["includes_files"])
        self.assertIsNotNone(sv.backup_status()["last_export"])
        # يُحذف كل شيء (كأن البرنامج اتمسح ونزل من جديد)، ثم تُستعاد النسخة من شاشة أول تشغيل (بلا مستخدمين)
        security.logout()
        engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
        shutil.rmtree(ATTACH_DIR, ignore_errors=True)
        Base.metadata.create_all(engine)
        self.assertFalse(sv.has_users())
        result = sv.restore_from_archive(archive)
        self.assertTrue(sv.has_users())
        self.assertTrue((ATTACH_DIR / "2026" / "legacy.pdf").exists())       # الملفات المنسوخة رجعت
        security.login(CurrentUser(1, "admin", "admin", "admin"))
        row = sv.get(rid)
        self.assertEqual((row.number, row.response_status), ("B1", "issued"))
        self.assertEqual(sv.list_attachments(rid)[0].file_path, "https://server/share/a.pdf")   # الهايبر لينك كما هو
        self.assertEqual([r.id for r in sv.related_records(rid)], [out])
        self.assertEqual(sv.list_presentations(rid, purpose="response")[0]["reply_id"], out)

    def test_rejects_bad_archives_and_requires_admin(self):
        bad = Path(tempfile.mkdtemp()) / "bad.zip"
        bad.write_bytes(b"not a zip")
        with self.assertRaises(AppError):
            sv.inspect_backup_archive(bad)
        import zipfile
        other = Path(tempfile.mkdtemp()) / "other.zip"
        with zipfile.ZipFile(other, "w") as z:
            z.writestr("hello.txt", "x")
        with self.assertRaises(AppError):
            sv.restore_from_archive(other)
        archive = sv.export_backup_archive(Path(tempfile.mkdtemp()) / "ok.zip", include_files=False)
        login("editor")
        self.assertTrue(sv.export_backup_archive(Path(tempfile.mkdtemp()) / "editor.zip", include_files=False).exists())   # المحرر ينسخ
        with self.assertRaises(PermissionDenied):
            sv.restore_from_archive(archive)                                   # الاستعادة للمدير فقط
        login("viewer")
        with self.assertRaises(PermissionDenied):
            sv.export_backup_archive(Path(tempfile.mkdtemp()) / "no.zip")

    def test_auto_backup_keeps_last_n(self):
        first = sv.auto_backup(keep=2)
        self.assertTrue(first and (first / "correspondence.db").exists())
        self.assertIsNone(sv.auto_backup(keep=2))                            # مرة كل يوم فقط
        folder = BACKUP_DIR / "auto"
        for i in range(3):                                                    # نسخ قديمة مصطنعة
            d = folder / f"auto_old{i}"; d.mkdir(); os.utime(d, (1_000_000 + i, 1_000_000 + i))
        os.utime(first, (1_000_100, 1_000_100))
        sv.auto_backup(keep=2)
        self.assertLessEqual(len([p for p in folder.iterdir() if p.is_dir()]), 3)


class TestSeenNotificationsAndReplyOptions(Base5):
    def setUp(self):
        super().setUp()
        scopehelper.see_all(self)

    def test_seen_by_co_requires_admin_and_opened_attachments(self):
        rid = self.mk(number="S1")
        self.assertFalse(sv.get(rid).seen_by_co)
        sv.add_attachment(rid, "ملف", "https://x/y.pdf")
        res = sv.mark_seen([rid])
        self.assertEqual((res["done"], res["skipped"][0][0]), ([], "S1"))          # لم تُفتح المرفقات
        sv.note_opened("correspondence", rid)
        self.assertEqual(sv.mark_seen([rid])["done"], [rid])
        r = sv.get(rid)
        self.assertEqual((r.seen_by_co, r.seen_by), (True, "admin"))
        no_files = self.mk(number="S2")
        self.assertEqual(sv.mark_seen([no_files])["done"], [no_files])               # بلا مرفقات: يُعلَّم مباشرة
        login("editor")
        with self.assertRaises(PermissionDenied):
            sv.mark_seen([self.mk(number="S3")])
        with self.assertRaises(PermissionDenied):
            sv.unmark_seen(rid)
        login("admin")
        sv.unmark_seen(rid)
        self.assertFalse(sv.get(rid).seen_by_co)

    def test_seen_filter_counts_and_sort(self):
        a = self.mk(number="A"); b = self.mk(number="B"); self.mk(number="C")
        sv.mark_seen([a, b])
        f = reports.Filters()
        self.assertEqual(reports.seen_counts(f, "correspondence"), {"unseen": 1, "seen": 2, "all": 3})
        self.assertEqual([r.number for r in reports.search_records(reports.Filters(seen="unseen"), "correspondence").rows], ["C"])
        self.assertEqual(reports.search_records(reports.Filters(seen="seen"), "correspondence").total, 2)
        d = reports.dashboard(reports.Filters(seen="unseen"))["indicators"]
        self.assertEqual(len(d["correspondence_وارد"]["items"]), 1)                    # العدادات تقل بعد التعليم
        for key in ("received", "seen"):
            self.assertEqual(reports.search_records(reports.Filters(), "correspondence", f"{key}_asc").total, 3)

    def test_signals_have_the_same_seen_behavior(self):
        rid = self.mk(kind="signal", number="G1")
        self.assertEqual(sv.mark_seen([rid], "signal")["done"], [rid])
        self.assertEqual(reports.seen_counts(reports.Filters(), "signal")["seen"], 1)

    def test_notifications_for_other_users(self):
        existing = {u.username: u for u in sv.list_users()}
        for name, role in (("notif_ed", "editor"), ("notif_ad", "admin")):
            if name not in existing:
                sv.create_user(name, name, "pass1234", role)
        users = {u.username: u for u in sv.list_users()}
        as_editor = lambda: security.login(CurrentUser(users["notif_ed"].id, "notif_ed", "محرر", "editor"))  # noqa: E731
        as_admin = lambda: security.login(CurrentUser(users["notif_ad"].id, "notif_ad", "مدير", "admin"))    # noqa: E731
        as_admin(); sv.mark_notifications_read()
        as_editor()
        rid = self.mk(number="N1", response_required=True, tasks={"response": {"branch": [sv.lookup_add("branch", "ب")]}})
        as_admin()
        self.assertGreaterEqual(sv.notification_count(), 1)
        self.assertIn("جديدة رقم N1", " ".join(n["text"] for n in sv.notifications()))
        sv.complete_presentation(sv.list_presentations(rid, purpose="response")[0]["id"], None, "هاتفيًا")
        as_editor()
        texts = " ".join(n["text"] for n in sv.notifications())
        self.assertIn("تم الرد على مكاتبة رقم N1", texts)
        self.assertIn("بدون صادر (هاتفيًا)", texts)
        sv.mark_notifications_read()
        self.assertEqual(sv.notification_count(), 0)
        login("admin")

    def _notif_users(self):
        existing = {u.username: u for u in sv.list_users()}
        for name, role in (("notif_ed", "editor"), ("notif_ad", "admin")):
            if name not in existing:
                sv.create_user(name, name, "pass1234", role)
        users = {u.username: u for u in sv.list_users()}
        ed = lambda: security.login(CurrentUser(users["notif_ed"].id, "notif_ed", "محرر", "editor"))     # noqa: E731
        ad = lambda: security.login(CurrentUser(users["notif_ad"].id, "notif_ad", "مدير", "admin"))      # noqa: E731
        return ed, ad

    def test_notifications_follow_task_state(self):
        ed, ad = self._notif_users()
        texts = lambda: " ".join(n["text"] for n in sv.notifications())                                   # noqa: E731
        ed()
        b = sv.lookup_add("branch", "ب")
        rid = self.mk(number="NS1", response_required=True, tasks={"response": {"branch": [b]}})
        info = self.mk(number="NS2")                                                  # لا يحتاج أي إجراء: إشعار ورود فقط
        ad()
        self.assertIn("جديدة رقم NS1", texts())
        self.assertIn("جديدة رقم NS2", texts())
        tid = sv.list_presentations(rid, purpose="response")[0]["id"]
        sv.complete_presentation(tid, None, "هاتفيًا")                                # انتهت المهمة
        self.assertNotIn("جديدة رقم NS1", texts())                                    # إشعار «جديدة» يزول
        self.assertIn("جديدة رقم NS2", texts())                                       # ما لا يحتاج إجراء يبقى معلومة
        ed()
        self.assertIn("تم الرد على مكاتبة رقم NS1", texts())                          # إشعار الإنجاز نفسه يبقى للآخرين
        ad()
        sv.reopen_presentation(tid, "سبب")                                            # إعادة فتح الرد
        self.assertIn("جديدة رقم NS1", texts())
        ed()
        self.assertNotIn("تم الرد على مكاتبة رقم NS1", texts())                       # لم يعد الرد قائمًا
        login("admin")

    def test_mark_single_notification_read_per_user(self):
        ed, ad = self._notif_users()
        ad(); sv.mark_notifications_read()
        ed(); r1 = self.mk(number="NR1"); r2 = self.mk(number="NR2"); sv.mark_notifications_read()
        ad()
        by_num = lambda: {n["text"].split("رقم ")[1].split(":")[0]: n for n in sv.notifications() if "جديدة رقم NR" in n["text"]}   # noqa: E731
        self.assertEqual(sv.notification_count(), 2)
        sv.mark_notification_read(by_num()["NR1"]["id"])                       # تعليم واحد فقط
        self.assertEqual(sv.notification_count(), 1)
        self.assertFalse(by_num()["NR1"]["unread"]); self.assertTrue(by_num()["NR2"]["unread"])
        sv.mark_notification_read(by_num()["NR1"]["id"])                       # التكرار لا يضر
        self.assertEqual(sv.notification_count(), 1)
        ed(); self.assertEqual(sv.notification_count(), 0)                     # القراءة خاصة بكل مستخدم
        ad(); sv.mark_notifications_read()                                     # «تعليم الكل» ما زال يعمل
        self.assertEqual(sv.notification_count(), 0)
        with Session() as s:                                                  # الحالة محفوظة في القاعدة (تبقى بعد إعادة التشغيل)
            from app.database import NotificationRead
            self.assertEqual(s.query(NotificationRead).count(), 0)            # صُفِّيت بعد «تعليم الكل»
        with self.assertRaises(AppError):
            sv.mark_notification_read(10 ** 9)
        login("admin")

    def test_notification_seen_follows_mark(self):
        ed, ad = self._notif_users()
        texts = lambda: " ".join(n["text"] for n in sv.notifications())                                   # noqa: E731
        ed(); rid = self.mk(number="NS3")
        ad(); self.assertEqual(sv.mark_seen([rid])["done"], [rid])
        ed(); self.assertIn("رقم NS3 شاهدها القائد", texts())
        ad(); sv.unmark_seen(rid)
        ed(); self.assertNotIn("رقم NS3 شاهدها القائد", texts())
        login("admin")

    def test_notification_count_matches_list_and_ignores_deleted(self):
        ed, ad = self._notif_users()
        ad(); sv.mark_notifications_read()
        ed(); r1 = self.mk(number="NS4"); r2 = self.mk(number="NS5")
        ad()
        unread = lambda: sum(1 for n in sv.notifications() if n["unread"])                                 # noqa: E731
        self.assertEqual(sv.notification_count(), unread())
        self.assertEqual(sv.notification_count(), 2)
        sv.soft_delete(r2)                                                            # المحذوف لا يُحسب
        self.assertEqual(sv.notification_count(), 1)
        self.assertEqual(sv.notification_count(), unread())
        login("admin")

    def test_reply_without_outgoing_option(self):
        b = sv.lookup_add("branch", "ب")
        rid = self.mk(response_required=True, tasks={"response": {"branch": [b]}})
        tid = sv.list_presentations(rid, purpose="response")[0]["id"]
        with self.assertRaises(AppError):
            sv.complete_presentation(tid)                                              # لا رقم ولا طريقة: مرفوض
        sv.complete_presentation(tid, None, "برقية شفرية")
        t = sv.list_presentations(rid, purpose="response")[0]
        self.assertEqual((t["status"], t["reply_id"], t["notes"]), ("completed", None, "برقية شفرية"))
        self.assertEqual(sv.get(rid).response_status, "issued")
        res = reports.search_records(reports.Filters(), "correspondence")
        self.assertIn("(بدون صادر: برقية شفرية)", res.wf[rid].responsible_with_replies)

    def test_lists_and_backup_open_to_editor_but_users_and_restore_not(self):
        login("editor")
        self.assertTrue(sv.lookup_add("entity", "جهة جديدة من المحرر"))
        self.assertTrue(security.can("manage_lists") and security.can("backup"))
        self.assertFalse(security.can("restore") or security.can("manage_users") or security.can("view_audit"))
        with self.assertRaises(PermissionDenied):
            sv.create_user("hacker1", "x", "pass1234", "admin")


class TestWeeklyBackupAndExport(Base5):
    def test_weekly_backup_outside_program_and_index_in_zip(self):
        rid = self.mk(number="W1")
        sv.add_attachment(rid, "ملف", "\\\\server\\share\\a.pdf")
        sig = self.mk(kind="signal", number="G9")
        sv.add_attachment(sig, "إشارة", "https://x/s.pdf", kind="signal")
        outside = Path(tempfile.mkdtemp(prefix="weekly_"))
        with self.assertRaises(AppError):
            sv.set_auto_backup_dir(DB_PATH.parent / "inside")                        # داخل data مرفوض
        sv.set_auto_backup_dir(outside)
        self.assertEqual(sv.auto_backup_dir(), outside)
        out = sv.weekly_backup()
        self.assertTrue(out and out.parent == outside and out.name.startswith("Weekly_"))
        self.assertIsNone(sv.weekly_backup())                                         # مرة كل أسبوع فقط
        self.assertIsNotNone(sv.backup_status()["last_weekly"])
        import zipfile, csv, io
        with zipfile.ZipFile(out) as z:
            self.assertIn("attachments_links.xlsx", z.namelist())
            rows = list(csv.reader(io.StringIO(z.read("attachments_links.csv").decode("utf-8-sig"))))
        paths = [r[6] for r in rows[1:]]
        self.assertIn("\\\\server\\share\\a.pdf", paths)                                   # مسار كل مرفق للمكاتبات
        self.assertIn("https://x/s.pdf", paths)                                         # وللإشارات
        sv.weekly_backup(force=True)
        sv.weekly_backup(keep=1, force=True)
        self.assertEqual(len(list(outside.glob("Weekly_*.zip"))), 1)                  # الاحتفاظ بآخر N

    def test_excel_export_has_everything(self):
        e1 = sv.lookup_add("entity", "الجهة س"); e2 = sv.lookup_add("entity", "جهة ص")
        b = sv.lookup_add("branch", "فرع"); p = sv.lookup_add("person", "ضابط", in_both=True)
        rid = self.mk(number="X1", origin_entity_id=e1, response_required=True, notes="ملاحظة مهمة",
                      targets={"branch": [b], "person": [p]}, tasks={"response": {"branch": [b]}})
        sv.add_attachment(rid, "كتاب", "https://srv/in.pdf")
        out = strip_att(sv.save(rec("صادر", "OUT-X1", recipient_entity_id=e2), None, ATT, []))
        sv.add_attachment(out, "رد", "https://srv/out.pdf")
        sv.complete_presentation(sv.list_presentations(rid, purpose="response")[0]["id"], out)
        sv.mark_seen([sv.get(rid).id][:0] or [])
        path = reports.export_records(reports.Filters(seen="unseen", date_from=clock.now().date()), "correspondence")
        import openpyxl
        wb = openpyxl.load_workbook(path)
        self.assertEqual(set(wb.sheetnames), {"ملخص", "المكاتبات", "المرفقات", "المراسلات المرتبطة", "التوزيعة", "مهام العرض والرد"})
        ws = wb["المكاتبات"]
        heads = [c.value for c in ws[1]]
        for need in ("الجهة الوارد منها", "الجهة الصادر إليها", "التوزيعة", "حالة الاطلاع", "المسؤول عن الرد", "روابط المرفقات",
                     "المراسلات المرتبطة", "تاريخ استلام المكاتبة"):
            self.assertIn(need, heads)
        row = {h: c.value for h, c in zip(heads, ws[2])}
        self.assertIn("القائد، ض.أ، ض.ع", row["التوزيعة"])
        self.assertIn("فرع ✔ (صادر OUT-X1)", " ".join(str(c.value) for r in ws.iter_rows(min_row=2) for c in r if c.value and "✔" in str(c.value)))
        links = wb["المرفقات"]
        targets = {links.cell(row=r, column=6).hyperlink.target for r in range(2, links.max_row + 1) if links.cell(row=r, column=6).hyperlink}
        self.assertEqual(targets, {"https://srv/in.pdf", "https://srv/out.pdf"})              # روابط قابلة للضغط
        pairs = wb["المراسلات المرتبطة"]
        self.assertEqual([c.value for c in pairs[2]][3], "OUT-X1")
        self.assertIn("الفلاتر", " ".join(str(c.value) for r in wb["ملخص"].iter_rows(min_row=2) for c in r))

    def test_audit_export_and_date_filter(self):
        self.mk(number="E1")
        rows = sv.list_audit("", None, clock.now().date(), clock.now().date())
        self.assertTrue(rows)
        self.assertEqual(sv.list_audit("", None, clock.now().date() + timedelta(days=1)), [])
        path = reports.export_audit(rows, {"create": "إضافة سجل"}, lambda d: d or "")
        import openpyxl
        self.assertEqual(openpyxl.load_workbook(path).worksheets[0].max_row, len(rows) + 1)
        login("editor")
        with self.assertRaises(PermissionDenied):
            sv.list_audit()


class TestNetworkShareMode(unittest.TestCase):
    def test_serialized_access_between_machines(self):
        """مجلد البيانات على مسار شبكة (محاكاة): 4 برامج تكتب معًا بالدور بقفل ملف ولا يحدث أي خطأ أو تلف."""
        import subprocess, textwrap
        data = Path(tempfile.mkdtemp(prefix="netshare_")) / "data"
        base = textwrap.dedent(f"""
            import os, sys
            os.environ["CORRESPONDENCE_DATA_DIR"] = {str(data)!r}
            os.environ["CORRESPONDENCE_FORCE_NETWORK"] = "1"
            sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})
            from datetime import date
            from app import clock, security, services as sv, database
            from app.security import CurrentUser
            assert database.STORAGE_IS_NETWORK
            sv.init_app()
            security.login(CurrentUser(1, "admin", "admin", "admin"))
        """)
        first = subprocess.run([sys.executable, "-c", base + "print(sv.storage_info()['journal_mode'])"],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout.strip(), "delete")                           # وضع الشبكة الآمن
        code = base + textwrap.dedent("""
            who = sys.argv[1]
            for i in range(15):
                sv.save({"type": "وارد", "number": f"N{who}-{i}", "date": clock.now().date(), "title": "t"}, None, [{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}], [])
            print("done")
        """)
        procs = [subprocess.Popen([sys.executable, "-c", code, str(n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for n in range(4)]
        for p in procs:
            out, err = p.communicate(timeout=240)
            self.assertEqual(p.returncode, 0, err)
        check = subprocess.run([sys.executable, "-c", base + "from app import reports\nprint(reports.search_records(reports.Filters(), 'correspondence', limit=None).total)\nimport sqlite3\nprint(sqlite3.connect(database.DB_PATH).execute('PRAGMA integrity_check').fetchone()[0])"],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(check.stdout.split(), ["60", "ok"], check.stderr)
        self.assertFalse((data / ".db.lock").exists())                             # القفل لا يبقى بعد الانتهاء


class TestDirectedEntity(Base5):
    """«الجهة الموجه إليها»: حقل مستقل عن «الصادر إليها» و«الوارد منها»، في المكاتبات والإشارات."""

    def test_independent_saved_listed_exported_for_both_modules(self):
        a = sv.lookup_add("entity", "الجهة أ"); b = sv.lookup_add("entity", "الجهة ب"); c = sv.lookup_add("entity", "الجهة ج")
        for kind in ("correspondence", "signal"):
            inc = self.mk(number="IN1", kind=kind, origin_entity_id=a, directed_entity_id=b)
            out = strip_att(sv.save(rec("صادر", "OUT1", recipient_entity_id=c, directed_entity_id=a), None, ATT, [], kind), kind)
            i, o = sv.get(inc, kind), sv.get(out, kind)
            self.assertEqual((i.origin_entity_id, i.directed_entity_id), (a, b))          # الوارد منها لم تتأثر
            self.assertEqual((o.recipient_entity_id, o.directed_entity_id), (c, a))       # الصادر إليها لم تتأثر
            # تعديل الجهة الموجه إليها لا يغيّر غيرها، وتعديل غيرها لا يغيّرها
            sv.save(rec("وارد", "IN1", origin_entity_id=c, directed_entity_id=b), inc, [], [], kind)
            i = sv.get(inc, kind)
            self.assertEqual((i.origin_entity_id, i.directed_entity_id, i.party), (c, b, "الجهة ج"))
            sv.save(rec("صادر", "OUT1", recipient_entity_id=c, directed_entity_id=None), out, [], [], kind)
            o = sv.get(out, kind)
            self.assertEqual((o.recipient_entity_id, o.directed_entity_id, o.party), (c, None, "الجهة ج"))
            res = reports.search_records(reports.Filters(), kind, "directed_asc")
            self.assertEqual({r.number: res.wf[r.id].directed for r in res.rows}, {"IN1": "الجهة ب", "OUT1": ""})
            for d in ("asc", "desc"):
                self.assertEqual(reports.search_records(reports.Filters(), kind, f"directed_{d}").total, 2)
            import openpyxl
            ws = openpyxl.load_workbook(reports.export_records(reports.Filters(), kind)).worksheets[1]
            heads = [x.value for x in ws[1]]
            self.assertEqual(heads.index("الجهة الوارد إليها"), heads.index("الجهة الوارد منها") + 1)      # الترتيب: وارد منها ← وارد إليها ← صادر إليها
            self.assertEqual(heads.index("الجهة الصادر إليها"), heads.index("الجهة الوارد إليها") + 1)
            vals = {r[heads.index(f"رقم {'المكاتبة' if kind == 'correspondence' else 'الإشارة'}")].value: r[heads.index("الجهة الوارد إليها")].value
                    for r in ws.iter_rows(min_row=2)}
            self.assertEqual(vals, {"IN1": "الجهة ب", "OUT1": None})

    def test_inactive_directed_entity_rejected_for_new_records(self):
        e = sv.lookup_add("entity", "قديمة")
        sv.lookup_set_active("entity", e, False)
        with self.assertRaises(AppError):
            self.mk(number="Z1", directed_entity_id=e)

    def test_migration_adds_column_keeps_old_data_and_copies_incoming_only(self):
        import subprocess, textwrap
        data = Path(tempfile.mkdtemp(prefix="mig11_")) / "data"
        code = textwrap.dedent(f"""
            import os, sys, sqlite3
            os.environ["CORRESPONDENCE_DATA_DIR"] = {str(data)!r}
            sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})
            from app import services as sv, migrations, database as db
            sv.init_app()
            from app import security
            from app.security import CurrentUser
            from datetime import date
            security.login(CurrentUser(1, "admin", "admin", "admin"))
            for kind in ("correspondence", "signal"):          # سجلات حقيقية بالقيم الافتراضية الصحيحة
                for ctype, num in (("وارد", "OLD-IN"), ("صادر", "OLD-OUT")):
                    sv.save({{"type": ctype, "number": num, "date": date(2025, 1, 1), "title": "قديم"}}, None, [{{"name": "ملف", "link": "https://example.com/a.pdf", "description": ""}}], [], kind)
            db.engine.dispose()
            c = sqlite3.connect(db.DB_PATH)
            for t in ("correspondence", "signals"):          # نحوّلها لشكل الإصدار 10 (بلا العمود الجديد) بقيم «الموجهة/الصادر إليها» القديمة
                c.execute(f"UPDATE {{t}} SET recipient_entity_id = CASE type WHEN 'وارد' THEN 7 ELSE 8 END")
                c.execute(f"ALTER TABLE {{t}} DROP COLUMN directed_entity_id")
            c.execute("PRAGMA user_version = 10"); c.commit(); c.close()
            backup = migrations.run(db.DB_PATH, db.BACKUP_DIR)
            c = sqlite3.connect(db.DB_PATH)
            print(c.execute("PRAGMA user_version").fetchone()[0], backup is not None)
            for t in ("correspondence", "signals"):
                print(t, c.execute(f"SELECT number, recipient_entity_id, directed_entity_id FROM {{t}} ORDER BY id").fetchall())
        """)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stdout.strip().splitlines()
        self.assertEqual(lines[0], f"{migrations.LATEST} True")                                  # رُحِّلت بنسخة احتياطية قبلها
        for line in lines[1:]:
            self.assertIn("('OLD-IN', 7, 7)", line)                                           # الوارد: نُسخت قيمة «الموجهة إليها»
            self.assertIn("('OLD-OUT', 8, None)", line)                                       # الصادر: لم يُلمس، والجديد فارغ


class TestMandatoryAttachments(Base5):
    """المرفق إلزامي عند إنشاء سجل جديد فقط (وارد/صادر، مكاتبات/إشارات)؛ تعديل السجلات القديمة بلا مرفق مسموح."""

    def test_new_record_without_attachment_rejected_everywhere(self):
        n = 0
        for kind in ("correspondence", "signal"):
            for ctype in ("وارد", "صادر"):
                n += 1
                num = f"NA{n}"
                with self.assertRaises(AppError):
                    sv.save(rec(ctype, num), None, [], [], kind)
                self.assertFalse(sv.search(num, kind=kind))              # لم يُحفظ شيء
                rid = sv.save(rec(ctype, num), None, ATT, [], kind)      # ومعه مرفق: يُحفظ
                self.assertEqual(len(sv.get(rid, kind).attachments), 1)

    def test_old_record_without_attachment_can_still_be_edited(self):
        with Session() as s, s.begin():          # سجل قديم بلا مرفقات (كما في قواعد البيانات الموجودة)
            from app.database import Correspondence
            old = Correspondence(type="وارد", number="OLD", date=date(2025, 1, 1), title="قديم")
            s.add(old); s.flush(); rid = old.id
        sv.save(rec("وارد", "OLD", title="بعد التعديل"), rid, [], [])      # لا يُطلب مرفق
        self.assertEqual(sv.get(rid).title, "بعد التعديل")

    def test_reply_record_requires_attachment(self):
        e = sv.lookup_add("entity", "الجهة")
        rid = self.mk(origin_entity_id=e, response_required=True)
        with self.assertRaises(AppError):
            sv.create_reply_record(rid, "777")
        self.assertFalse(sv.search("777"))
        out = sv.create_reply_record(rid, "777", attachments=ATT)
        self.assertEqual(sv.get(out).number, "777")


class TestMigrationV13(unittest.TestCase):
    def test_v12_to_v13_adds_visit_tables_and_keeps_records(self):
        """الترحيل 13 يضيف جداول الزيارات فقط، ولا يغيّر المكاتبات والإشارات، ويحتفظ بنسخة احتياطية بالنسخة 12."""
        d = Path(tempfile.mkdtemp()) / "v12.db"
        conn = sqlite3.connect(d, isolation_level=None)
        conn.executescript("""
            CREATE TABLE correspondence (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(10), number VARCHAR(50),
              code VARCHAR(50) DEFAULT '', date DATE, title VARCHAR(300), subject TEXT DEFAULT '', department VARCHAR(120) DEFAULT '',
              party VARCHAR(200) DEFAULT '', status VARCHAR(30) DEFAULT 'جديدة', importance VARCHAR(30) DEFAULT 'عادية',
              confidentiality VARCHAR(30) DEFAULT 'عادية', employee VARCHAR(120) DEFAULT '', notes TEXT DEFAULT '',
              is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME);
            CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, correspondence_id INTEGER, file_name VARCHAR(300),
              file_path VARCHAR(500), created_at DATETIME);
            CREATE TABLE options (id INTEGER PRIMARY KEY AUTOINCREMENT, kind VARCHAR(20), value VARCHAR(200));
            INSERT INTO correspondence (id,type,number,date,title,department,party) VALUES (4,'وارد','77','2025-04-04','قديمة','قسم ص','جهة ص');
        """)
        conn.execute("BEGIN")
        for step in range(1, 13):
            for st in migrations.STEPS.get(step, []):
                conn.execute(st)
        conn.execute("PRAGMA user_version = 12")
        conn.execute("COMMIT")
        tables = lambda c: {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}      # noqa: E731
        before_tables = tables(conn)
        before = {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in ("correspondence", "signals", "attachments", "record_targets")}
        conn.close()
        backup = migrations.run(d, Path(tempfile.mkdtemp()))
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        new = tables(conn) - before_tables
        self.assertTrue({"companies", "visit_types", "visits", "visit_targets", "visit_records",
                         "voyage_categories", "voyages", "voyage_records"} <= new, new)     # الترحيل يصل إلى LATEST (وتُضاف جداول أحدث لاحقًا)
        for t, rows in before.items():                                         # لا تغيير في أي جدول قديم (الأعمدة الجديدة تُضاف في آخر الصف فقط)
            after = conn.execute(f"SELECT * FROM {t}").fetchall()
            self.assertEqual(len(after), len(rows), t)
            self.assertEqual([r[:len(b)] for r, b in zip(after, rows)], rows, t)
        conn.execute("INSERT INTO visit_records (visit_id, kind, record_id, role, linked_at) VALUES (1,'correspondence',4,'related','2025-05-05')")
        with self.assertRaises(sqlite3.IntegrityError):                        # منع تكرار نفس السجل بنفس الدور
            conn.execute("INSERT INTO visit_records (visit_id, kind, record_id, role, linked_at) VALUES (1,'correspondence',4,'related','2025-05-06')")
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))                 # النسخة الاحتياطية: القاعدة القديمة كما كانت
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 12)
        self.assertNotIn("visits", tables(old))
        old.close()


LEGACY_SQL = """
    CREATE TABLE correspondence (id INTEGER PRIMARY KEY AUTOINCREMENT, type VARCHAR(10), number VARCHAR(50),
      code VARCHAR(50) DEFAULT '', date DATE, title VARCHAR(300), subject TEXT DEFAULT '', department VARCHAR(120) DEFAULT '',
      party VARCHAR(200) DEFAULT '', status VARCHAR(30) DEFAULT 'جديدة', importance VARCHAR(30) DEFAULT 'عادية',
      confidentiality VARCHAR(30) DEFAULT 'عادية', employee VARCHAR(120) DEFAULT '', notes TEXT DEFAULT '',
      is_deleted BOOLEAN DEFAULT 0, created_at DATETIME, updated_at DATETIME);
    CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, correspondence_id INTEGER, file_name VARCHAR(300),
      file_path VARCHAR(500), created_at DATETIME);
    CREATE TABLE options (id INTEGER PRIMARY KEY AUTOINCREMENT, kind VARCHAR(20), value VARCHAR(200));
    INSERT INTO correspondence (id,type,number,date,title,department,party) VALUES (4,'وارد','77','2025-04-04','قديمة','قسم ص','جهة ص');
"""


def legacy_db_at(version: int) -> Path:
    """قاعدة قديمة مبنية بخطوات الترحيل حتى الإصدار المطلوب (لاختبار الترحيل التالي لها)."""
    d = Path(tempfile.mkdtemp()) / f"v{version}.db"
    conn = sqlite3.connect(d, isolation_level=None)
    conn.executescript(LEGACY_SQL)
    conn.execute("BEGIN")
    for step in range(1, version + 1):
        for st in migrations.STEPS.get(step, []):
            conn.execute(st)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.execute("COMMIT")
    conn.close()
    return d


class TestMigrationV14(unittest.TestCase):
    TABLES = ("correspondence", "signals", "attachments", "record_targets", "visits", "visit_records", "companies")

    def test_v13_to_v14_adds_voyage_tables_and_keeps_data(self):
        d = legacy_db_at(13)
        conn = sqlite3.connect(d)
        conn.execute("INSERT INTO companies (name, is_active, created_at) VALUES ('ش', 1, '2025-01-01')")
        conn.execute("INSERT INTO visits (company_id, subject, start_date, end_date, created_at) VALUES (1,'ز','2025-05-01','2025-05-02','2025-01-01')")
        conn.commit()
        tables = lambda c: {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}      # noqa: E731
        before_tables = tables(conn)
        before = {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in self.TABLES}
        conn.close()
        backup = migrations.run(d, Path(tempfile.mkdtemp()))
        self.assertIsNotNone(backup)
        conn = sqlite3.connect(d)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertTrue({"voyage_categories", "voyages", "voyage_records"} <= tables(conn) - before_tables)
        for t, rows in before.items():                                         # لا تغيير في أي جدول قديم (ومنها الزيارات؛ الأعمدة الجديدة في آخر الصف فقط)
            after = conn.execute(f"SELECT * FROM {t}").fetchall()
            self.assertEqual(len(after), len(rows), t)
            self.assertEqual([r[:len(b)] for r, b in zip(after, rows)], rows, t)
        conn.close()
        old = sqlite3.connect(next(Path(backup).glob("*.db")))                 # النسخة الاحتياطية بالإصدار 13 بلا جداول الطلعات
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 13)
        self.assertNotIn("voyages", tables(old))
        old.close()

    def test_voyage_schema_constraints(self):
        d = legacy_db_at(14)
        conn = sqlite3.connect(d)
        conn.execute("INSERT INTO voyage_categories (name, is_active, created_at) VALUES ('تدريب', 1, '2025-01-01')")
        ins = "INSERT INTO voyages (name, category_id, start_at, end_at, sea_hours, nautical_miles, created_at) VALUES (?,?,?,?,?,?,'2025-01-01')"
        conn.execute(ins, ("ط1", 1, "2025-06-01 08:00:00", "2025-06-01 16:00:00", None, None))     # لم تُدخَل
        conn.execute(ins, ("ط2", 1, "2025-06-02 08:00:00", "2025-06-02 16:00:00", 0, 0))           # أُدخلت صفرًا
        rows = conn.execute("SELECT sea_hours, nautical_miles FROM voyages ORDER BY id").fetchall()
        self.assertEqual(rows[0], (None, None))                                # NULL تبقى NULL (ليست صفرًا)
        self.assertEqual(rows[1], (0, 0))
        self.assertEqual(conn.execute("SELECT is_deleted, crew_list_link, success_report_id FROM voyages WHERE id=1").fetchone(), (0, "", None))
        conn.execute("INSERT INTO voyage_records (voyage_id, kind, record_id, linked_at) VALUES (1,'correspondence',4,'2025-06-03')")
        conn.execute("INSERT INTO voyage_records (voyage_id, kind, record_id, linked_at) VALUES (1,'signal',4,'2025-06-03')")   # نوع آخر
        conn.execute("INSERT INTO voyage_records (voyage_id, kind, record_id, linked_at) VALUES (2,'correspondence',4,'2025-06-03')")   # طلعة أخرى
        with self.assertRaises(sqlite3.IntegrityError):                        # منع تكرار نفس السجل على نفس الطلعة
            conn.execute("INSERT INTO voyage_records (voyage_id, kind, record_id, linked_at) VALUES (1,'correspondence',4,'2025-06-04')")
        with self.assertRaises(sqlite3.IntegrityError):                        # اسم البند فريد
            conn.execute("INSERT INTO voyage_categories (name, is_active, created_at) VALUES ('تدريب', 1, '2025-01-02')")
        conn.close()


class TestVoyageModels(Base5):
    def test_models_and_category_lookup(self):
        from app.database import Voyage, VoyageRecord
        cat = sv.lookup_add("voyage_category", "تدريب")
        with self.assertRaises(AppError):
            sv.lookup_add("voyage_category", "تدريب")                          # الاسم فريد
        self.assertEqual([c.name for c in sv.lookup_list("voyage_category")], ["تدريب"])
        self.assertEqual(sv.lookup_list("entity"), [])                          # قائمة مستقلة عن بقية القوائم
        with Session() as s, s.begin():
            v = Voyage(name="ط", category_id=cat, start_at=datetime(2026, 1, 1, 8), end_at=datetime(2026, 1, 1, 16))
            s.add(v); s.flush(); vid = v.id
        with Session() as s:
            v = s.get(Voyage, vid)
            self.assertIsNone(v.sea_hours); self.assertIsNone(v.nautical_miles)    # لم تُدخَل ≠ 0
            self.assertEqual((v.crew_list_link, v.success_report_id, v.is_deleted), ("", None, False))
        sv.lookup_set_active("voyage_category", cat, False)                     # التعطيل بدل الحذف
        self.assertEqual(sv.lookup_list("voyage_category"), [])                 # لا يظهر عند إنشاء طلعة جديدة
        self.assertEqual([c.name for c in sv.lookup_list("voyage_category", False)], ["تدريب"])     # ويبقى محفوظًا
        with Session() as s, s.begin():
            s.add(VoyageRecord(voyage_id=vid, kind="correspondence", record_id=1))
        with self.assertRaises(Exception):
            with Session() as s, s.begin():
                s.add(VoyageRecord(voyage_id=vid, kind="correspondence", record_id=1))      # قيد التكرار


class VoyageBase(Base5):
    def setUp(self):
        super().setUp()
        self.cat = sv.lookup_add("voyage_category", "تدريب")
        self.now = datetime(2026, 6, 10, 12, 0)

    def data(self, start=None, end=None, **kw):
        d = {"name": "طلعة 1", "category_id": self.cat, "topic": "تدريب بحري",
             "start_at": start or datetime(2026, 6, 10, 8, 0), "end_at": end or datetime(2026, 6, 10, 16, 0)}
        d.update(kw)
        return d

    def complete(self, vid, report=True, crew=True):
        """يضع متطلبات الاستكمال مباشرة في القاعدة (واجهات تعيينها في مراحل لاحقة)."""
        from app.database import Voyage
        with Session() as s, s.begin():
            v = s.get(Voyage, vid)
            if report:
                v.success_report_id = self.mk("صادر", f"RP{vid}")
            if crew:
                v.crew_list_link = r"\\server\share\crew.pdf"

    def state(self, vid):
        return vo.get_voyage(vid, self.now)["state"]["key"]

class TestVoyages(VoyageBase):
    def test_validation(self):
        for bad in ({"name": " "}, {"topic": ""}, {"category_id": None}, {"start_at": None},
                    {"end_at": datetime(2026, 6, 10, 8, 0)},                       # النهاية = البداية مرفوضة
                    {"end_at": datetime(2026, 6, 10, 7, 0)}, {"sea_hours": "-1"}, {"nautical_miles": "abc"}):
            with self.assertRaises(AppError):
                vo.save_voyage(self.data(**bad))
        self.assertEqual(vo.list_voyages(), [])                                    # لم يُحفظ شيء

    def test_null_vs_zero_and_edit(self):
        vid = vo.save_voyage(self.data())
        v = vo.get_voyage(vid, self.now)
        self.assertIsNone(v["sea_hours"]); self.assertFalse(v["requirements"]["sea_hours"])
        vo.save_voyage(self.data(sea_hours="0", nautical_miles=" 12,5 "), vid)      # الصفر مُدخَل، والفاصلة العربية/العشرية مقبولة
        v = vo.get_voyage(vid, self.now)
        self.assertEqual((v["sea_hours"], v["nautical_miles"]), (0.0, 12.5))
        self.assertTrue(v["requirements"]["sea_hours"] and v["requirements"]["nautical_miles"])
        vo.save_voyage(self.data(sea_hours="", nautical_miles=""), vid)             # الفراغ يعيدها NULL (لم تُدخَل)
        self.assertIsNone(vo.get_voyage(vid, self.now)["sea_hours"])

    def test_state_matrix(self):
        up = vo.save_voyage(self.data(datetime(2026, 6, 11, 8), datetime(2026, 6, 11, 16)))
        on = vo.save_voyage(self.data(datetime(2026, 6, 10, 8), datetime(2026, 6, 10, 16)))
        self.assertEqual(self.state(up), vo.UPCOMING)
        self.assertEqual(self.state(on), vo.ONGOING)
        past = dict(start=datetime(2026, 6, 1, 8), end=datetime(2026, 6, 1, 16))
        vid = vo.save_voyage(self.data(past["start"], past["end"]))
        self.assertEqual(self.state(vid), vo.NEEDS_COMPLETION)                      # انتهت وناقصة الأربعة
        self.assertEqual(vo.get_voyage(vid, self.now)["completion"], {"done": 0, "total": 4, "percent": 0})
        vo.save_voyage(self.data(past["start"], past["end"], sea_hours="0", nautical_miles="0"), vid)
        self.assertEqual(self.state(vid), vo.NEEDS_COMPLETION)                      # ناقصة تقرير وكشف
        self.assertEqual(vo.get_voyage(vid, self.now)["completion"]["done"], 2)
        self.complete(vid, report=True, crew=False)
        self.assertEqual(self.state(vid), vo.NEEDS_COMPLETION)                      # ناقصة كشف الطاقم فقط
        self.complete(vid, report=False, crew=True)
        self.assertEqual(self.state(vid), vo.COMPLETED)                             # الأربعة مكتملة
        self.assertEqual(vo.get_voyage(vid, self.now)["completion"], {"done": 4, "total": 4, "percent": 100})
        vo.save_voyage(self.data(datetime(2026, 6, 12, 8), datetime(2026, 6, 12, 16), sea_hours="0", nautical_miles="0"), vid)
        self.assertEqual(self.state(vid), vo.UPCOMING)                              # تعديل التواريخ يعيد الحالة (والاكتمال لا يمنع التعديل)
        self.assertEqual(vo.get_voyage(vid, self.now)["completion"]["done"], 4)

    def test_each_missing_requirement_blocks_completion(self):
        from app.database import Voyage
        for missing in ("success_report", "crew_list", "sea_hours", "nautical_miles"):
            vid = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16), name=f"ط-{missing}",
                                           sea_hours=None if missing == "sea_hours" else "5",
                                           nautical_miles=None if missing == "nautical_miles" else "40"))
            self.complete(vid, report=missing != "success_report", crew=missing != "crew_list")
            v = vo.get_voyage(vid, self.now)
            self.assertFalse(v["requirements"][missing], missing)
            self.assertEqual(v["state"]["key"], vo.NEEDS_COMPLETION, missing)

    def test_success_report_must_be_live_outgoing(self):
        from app.database import Voyage
        vid = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16), sea_hours="5", nautical_miles="40"))
        self.complete(vid, report=True, crew=True)
        self.assertEqual(self.state(vid), vo.COMPLETED)
        with Session() as s:
            rid = s.get(Voyage, vid).success_report_id
        sv.soft_delete(rid)                                                         # حُذف التقرير من المكاتبات
        self.assertEqual(self.state(vid), vo.NEEDS_COMPLETION)                      # لا تبقى مكتملة خطأً
        incoming = self.mk(number="IN9")
        with Session() as s, s.begin():
            s.get(Voyage, vid).success_report_id = incoming                         # وارد لا يصلح تقريرًا
        self.assertFalse(vo.get_voyage(vid, self.now)["requirements"]["success_report"])
        with Session() as s, s.begin():
            s.get(Voyage, vid).success_report_id = 99999                            # مرجع مفقود: يُعالج بأمان
        self.assertEqual(self.state(vid), vo.NEEDS_COMPLETION)

    def test_list_filters_and_search(self):
        other = sv.lookup_add("voyage_category", "اختبار")
        a = vo.save_voyage(self.data(datetime(2026, 1, 5, 8), datetime(2026, 1, 5, 16), name="طلعة الشتاء", topic="رماية"))
        b = vo.save_voyage(self.data(datetime(2026, 6, 20, 8), datetime(2026, 6, 20, 16), name="طلعة الصيف", category_id=other))
        self.assertEqual([v["id"] for v in vo.list_voyages(now=self.now)], [b, a])             # الأحدث بداية أولًا
        self.assertEqual([v["id"] for v in vo.list_voyages(category_id=other, now=self.now)], [b])
        self.assertEqual([v["id"] for v in vo.list_voyages(state=vo.UPCOMING, now=self.now)], [b])
        self.assertEqual([v["id"] for v in vo.list_voyages(state=vo.NEEDS_COMPLETION, now=self.now)], [a])
        self.assertEqual([v["id"] for v in vo.list_voyages(date_from=date(2026, 6, 1), date_to=date(2026, 6, 30), now=self.now)], [b])
        self.assertEqual([v["id"] for v in vo.list_voyages(date_to=date(2026, 1, 5), now=self.now)], [a])   # اليوم الأخير شامل
        self.assertEqual([v["id"] for v in vo.list_voyages("رماية", now=self.now)], [a])
        self.assertEqual([v["id"] for v in vo.list_voyages("الصيف اختبار", now=self.now)], [b])

    def test_inactive_category_rules(self):
        vid = vo.save_voyage(self.data())
        sv.lookup_set_active("voyage_category", self.cat, False)
        with self.assertRaises(AppError):
            vo.save_voyage(self.data(name="جديدة"))                                 # لا تُنشأ طلعة جديدة ببند موقوف
        vo.save_voyage(self.data(notes="تعديل"), vid)                                # الطلعة القديمة تحتفظ ببندها وتُعدَّل
        v = vo.get_voyage(vid)
        self.assertEqual((v["category"], v["category_active"]), ("تدريب", False))

    def test_delete_admin_only_and_keeps_records(self):
        vid = vo.save_voyage(self.data())
        rec = self.mk(number="KEEP1")
        login("editor")
        with self.assertRaises(PermissionDenied):
            vo.delete_voyage(vid)
        login("viewer")
        with self.assertRaises(PermissionDenied):
            vo.save_voyage(self.data(name="x"))
        with self.assertRaises(PermissionDenied):
            vo.delete_voyage(vid)
        login("admin")
        self.assertEqual(len(vo.list_voyages()), 1)
        vo.delete_voyage(vid)
        self.assertEqual(vo.list_voyages(), [])
        with self.assertRaises(AppError):
            vo.get_voyage(vid)
        self.assertEqual([r.id for r in sv.search("KEEP1")], [rec])                  # المكاتبات لم تتأثر
        with Session() as s:
            from app.database import Voyage
            self.assertTrue(s.get(Voyage, vid).is_deleted)                           # حذف ناعم

    def test_audit_entries(self):
        from app.database import AuditLog
        vid = vo.save_voyage(self.data())
        vo.save_voyage(self.data(name="اسم جديد", sea_hours="3"), vid)
        vo.save_voyage(self.data(name="اسم جديد", sea_hours="3"), vid)                # بلا تغيير: بلا حدث
        vo.delete_voyage(vid)
        with Session() as s:
            actions = [a.action for a in s.query(AuditLog).filter_by(entity="voyage", entity_id=vid).order_by(AuditLog.id)]
        self.assertEqual(actions, ["voyage_add", "voyage_update", "voyage_delete"])

    def test_queries_do_not_grow_with_count(self):
        from sqlalchemy import event
        def count(fn):
            n = [0]
            hook = lambda *_a: n.__setitem__(0, n[0] + 1)                           # noqa: E731
            event.listen(engine, "before_cursor_execute", hook)
            try:
                fn()
            finally:
                event.remove(engine, "before_cursor_execute", hook)
            return n[0]
        for i in range(3):
            self.complete(vo.save_voyage(self.data(name=f"ط{i}")))
        few = count(vo.list_voyages)
        for i in range(3, 30):
            self.complete(vo.save_voyage(self.data(name=f"ط{i}")))
        self.assertEqual(few, count(vo.list_voyages))


class TestVoyageLinks(VoyageBase):
    """ربط الطلعات بالمكاتبات والإشارات وتعيين تقرير النجاح."""

    def setUp(self):
        super().setUp()
        self.v1 = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16), sea_hours="5", nautical_miles="40"))
        self.v2 = vo.save_voyage(self.data(datetime(2026, 6, 2, 8), datetime(2026, 6, 2, 16), name="طلعة 2"))

    def test_many_to_many_and_duplicates(self):
        c1, c2, sg = self.mk(number="L1"), self.mk("صادر", "L2"), self.mk(number="S1", kind="signal")
        vo.link_record(self.v1, "correspondence", c1); vo.link_record(self.v1, "correspondence", c2)    # عدة مكاتبات في طلعة
        vo.link_record(self.v1, "signal", sg)
        vo.link_record(self.v2, "correspondence", c1); vo.link_record(self.v2, "signal", sg)             # نفس السجل في عدة طلعات
        for kind, rid in (("correspondence", c1), ("signal", sg)):
            with self.assertRaises(AppError):
                vo.link_record(self.v1, kind, rid)                                  # لا تكرار
        links = vo.get_voyage_links(self.v1)
        self.assertEqual([x["record_id"] for x in links["correspondence"]], [c1, c2])
        self.assertEqual([x["record_id"] for x in links["signal"]], [sg])
        self.assertEqual({x["voyage_id"] for x in vo.voyages_of_record("correspondence", c1)}, {self.v1, self.v2})
        self.assertEqual({x["voyage_id"] for x in vo.voyages_of_record("signal", sg)}, {self.v1, self.v2})
        self.assertEqual(vs.visits_of_record("correspondence", c1), [])               # منفصل عن ربط الزيارات

    def test_unlink_keeps_records(self):
        c1 = self.mk(number="U1")
        vo.link_record(self.v1, "correspondence", c1)
        vo.unlink_record(self.v1, "correspondence", c1)
        self.assertEqual(vo.get_voyage_links(self.v1)["correspondence"], [])
        self.assertEqual([r.id for r in sv.search("U1")], [c1])                       # السجل باقٍ
        with self.assertRaises(AppError):
            vo.unlink_record(self.v1, "correspondence", c1)
        vo.link_record(self.v1, "correspondence", c1)                                  # ويمكن إعادة ربطه
        sv.soft_delete(c1)                                                             # حذف السجل يخفيه من الطلعة ولا يكسر شيئًا
        self.assertEqual(vo.get_voyage_links(self.v1)["correspondence"], [])
        with self.assertRaises(AppError):
            vo.link_record(self.v2, "correspondence", c1)                              # لا ربط بسجل محذوف

    def test_success_report_explicit_only_outgoing_correspondence(self):
        out, inc = self.mk("صادر", "R1"), self.mk(number="R2")
        vo.link_record(self.v1, "correspondence", out)                                 # مجرد الربط ليس تقرير نجاح
        self.assertFalse(vo.get_voyage(self.v1, self.now)["requirements"]["success_report"])
        with self.assertRaises(AppError):
            vo.set_success_report(self.v1, inc)                                        # الوارد مرفوض
        with self.assertRaises(AppError):
            vo.set_success_report(self.v1, 99999)
        self.assertIsNone(vo.get_voyage_links(self.v1)["report"])
        vo.set_success_report(self.v1, out)
        self.assertTrue(vo.get_voyage(self.v1, self.now)["requirements"]["success_report"])
        self.assertEqual(vo.get_voyage_links(self.v1)["report"]["number"], "R1")
        with self.assertRaises(AppError):
            vo.set_success_report(self.v1, out)                                        # معيَّن بالفعل
        out2 = self.mk("صادر", "R3")
        vo.set_success_report(self.v1, out2)                                           # استبدال
        self.assertEqual(vo.get_voyage_links(self.v1)["report"]["number"], "R3")
        vo.clear_success_report(self.v1)                                               # إزالة التعيين فقط
        self.assertIsNone(vo.get_voyage_links(self.v1)["report"])
        self.assertEqual({r.id for r in sv.search("R")}, {out, inc, out2})            # المكاتبات باقية
        with self.assertRaises(AppError):
            vo.clear_success_report(self.v1)

    def test_deleted_report_reverts_status_and_is_flagged(self):
        self.complete(self.v1, report=False, crew=True)
        out = self.mk("صادر", "R9")
        vo.set_success_report(self.v1, out)
        self.assertEqual(self.state(self.v1), vo.COMPLETED)
        sv.soft_delete(out)
        self.assertEqual(self.state(self.v1), vo.NEEDS_COMPLETION)
        rep = vo.get_voyage_links(self.v1)["report"]
        self.assertFalse(rep["valid"]); self.assertEqual(rep["problem"], "محذوفة")
        vo.set_success_report(self.v1, self.mk("صادر", "R10"))                         # الاستبدال يعيدها مكتملة
        self.assertEqual(self.state(self.v1), vo.COMPLETED)

    def test_permissions_and_audit(self):
        from app.database import AuditLog
        c1 = self.mk(number="P1")
        login("viewer")
        for call in (lambda: vo.link_record(self.v1, "correspondence", c1), lambda: vo.set_success_report(self.v1, c1),
                     lambda: vo.unlink_record(self.v1, "correspondence", c1), lambda: vo.clear_success_report(self.v1)):
            with self.assertRaises(PermissionDenied):
                call()
        login("editor")
        vo.link_record(self.v1, "correspondence", c1)                                  # المحرر يربط
        login("admin")
        out = self.mk("صادر", "P2")
        vo.set_success_report(self.v1, out); vo.set_success_report(self.v1, self.mk("صادر", "P3")); vo.clear_success_report(self.v1)
        vo.unlink_record(self.v1, "correspondence", c1)
        with Session() as s:
            actions = [a.action for a in s.query(AuditLog).filter_by(entity="voyage", entity_id=self.v1).order_by(AuditLog.id)]
        self.assertEqual(actions, ["voyage_add", "voyage_link", "voyage_report_set", "voyage_report_change",
                                   "voyage_report_clear", "voyage_unlink"])

    def test_deleted_voyage_hidden_links_kept(self):
        c1 = self.mk(number="D1")
        vo.link_record(self.v1, "correspondence", c1)
        vo.delete_voyage(self.v1)
        self.assertEqual(vo.voyages_of_record("correspondence", c1), [])
        with self.assertRaises(AppError):
            vo.link_record(self.v1, "correspondence", self.mk(number="D2"))
        self.assertEqual([r.id for r in sv.search("D1")], [c1])
        self.assertEqual([v["id"] for v in vo.voyage_choices()], [self.v2])

    def test_cards_data_with_links_and_followup(self):
        c1, sg, rep = self.mk(number="CD1"), self.mk(number="CS1", kind="signal"), self.mk("صادر", "CR1")
        vo.link_record(self.v1, "correspondence", c1); vo.link_record(self.v2, "correspondence", c1)
        vo.link_record(self.v1, "signal", sg); vo.set_success_report(self.v1, rep)
        rows = {r["id"]: r for r in vo.list_voyages(with_links=True, now=self.now)}
        a, b = rows[self.v1], rows[self.v2]
        self.assertEqual([x["record_id"] for x in a["correspondence"]], [c1]); self.assertEqual([x["record_id"] for x in a["signal"]], [sg])
        self.assertEqual([x["record_id"] for x in b["correspondence"]], [c1]); self.assertEqual(b["signal"], [])
        self.assertTrue(a["report"]["valid"] and a["report"]["number"] == "CR1"); self.assertIsNone(b["report"])
        self.assertNotIn("correspondence", vo.list_voyages(now=self.now)[0])              # بدون الروابط افتراضيًا (أخف)
        sv.soft_delete(rep); sv.soft_delete(sg, "signal")
        a = {r["id"]: r for r in vo.list_voyages(with_links=True, now=self.now)}[self.v1]
        self.assertEqual(a["signal"], [])                                                   # المحذوف يختفي من البطاقة
        self.assertFalse(a["report"]["valid"]); self.assertEqual(a["report"]["problem"], "محذوفة")

    def test_needs_followup(self):
        d = lambda start, end, **kw: vo.get_voyage(vo.save_voyage(self.data(start, end, name=f"م{start}", **kw)), self.now)     # noqa: E731
        day = timedelta(days=1)
        soon = d(self.now + 2 * day, self.now + 2 * day + timedelta(hours=8))
        far = d(self.now + 9 * day, self.now + 9 * day + timedelta(hours=8))
        ongoing = d(self.now - timedelta(hours=1), self.now + timedelta(hours=5))
        ended = d(self.now - 4 * day, self.now - 4 * day + timedelta(hours=8))
        self.assertEqual([vo.needs_followup(x, self.now) for x in (soon, far, ongoing, ended)], [True, False, False, True])
        self.complete(ended["id"])
        vo.save_voyage(self.data(self.now - 4 * day, self.now - 4 * day + timedelta(hours=8), name=ended["name"], sea_hours="5", nautical_miles="9"), ended["id"])
        self.assertFalse(vo.needs_followup(vo.get_voyage(ended["id"], self.now), self.now))   # اكتملت: تختفي من المتابعة

    def test_cards_queries_do_not_grow(self):
        from sqlalchemy import event
        def count():
            n = [0]
            hook = lambda *_a: n.__setitem__(0, n[0] + 1)                                   # noqa: E731
            event.listen(engine, "before_cursor_execute", hook)
            try:
                vo.list_voyages(with_links=True, now=self.now)
            finally:
                event.remove(engine, "before_cursor_execute", hook)
            return n[0]
        c = self.mk(number="QC0"); vo.link_record(self.v1, "correspondence", c); vo.set_success_report(self.v1, self.mk("صادر", "QR0"))
        vo.link_record(self.v1, "signal", self.mk(number="QS-1", kind="signal"))              # النوعان حاضران في القياس الأول
        few = count()
        for i in range(25):
            v = vo.save_voyage(self.data(name=f"ك{i}"))
            vo.link_record(v, "correspondence", c); vo.link_record(v, "signal", self.mk(number=f"QS{i}", kind="signal"))
            vo.set_success_report(v, self.mk("صادر", f"QR{i + 1}"))
        self.assertEqual(few, count())

    def test_link_queries_do_not_grow(self):
        from sqlalchemy import event
        def count(fn):
            n = [0]
            hook = lambda *_a: n.__setitem__(0, n[0] + 1)                           # noqa: E731
            event.listen(engine, "before_cursor_execute", hook)
            try:
                fn()
            finally:
                event.remove(engine, "before_cursor_execute", hook)
            return n[0]
        for i in range(3):
            vo.link_record(self.v1, "correspondence", self.mk(number=f"Q{i}"))
        few = count(lambda: vo.get_voyage_links(self.v1))
        for i in range(3, 30):
            vo.link_record(self.v1, "correspondence", self.mk(number=f"Q{i}"))
        self.assertEqual(few, count(lambda: vo.get_voyage_links(self.v1)))


class TestVoyageCrew(VoyageBase):
    """كشف الطاقم (ملف خارجي) + متطلبات الاستكمال + تنبيهات القيم غير المعتادة."""

    def setUp(self):
        super().setUp()
        self.v = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16), sea_hours="5", nautical_miles="40"))

    def test_add_replace_remove_and_validation(self):
        for bad in ("", "   ", "ملف.pdf", "crew.docx", "ftp://x/y.pdf"):
            with self.assertRaises(AppError):
                vo.set_crew_list(self.v, bad)                                      # رابط غير صالح
        self.assertEqual(vo.get_voyage(self.v)["crew_list_link"], "")
        for good in (r"\\server\share\crew.pdf", r"Z:\طلعات\كشف.docx", "https://server/crew.pdf", ' "Z:\\a\\b.pdf" '):
            vo.set_crew_list(self.v, good)
            self.assertTrue(vo.get_voyage(self.v)["requirements"]["crew_list"])
        self.assertEqual(vo.get_voyage(self.v)["crew_list_link"], r"Z:\a\b.pdf")        # تُنظَّف علامات الاقتباس
        vo.clear_crew_list(self.v)
        self.assertFalse(vo.get_voyage(self.v)["requirements"]["crew_list"])
        with self.assertRaises(AppError):
            vo.clear_crew_list(self.v)

    def test_crew_link_is_required_for_completion(self):
        self.complete(self.v, report=True, crew=False)
        self.assertEqual(self.state(self.v), vo.NEEDS_COMPLETION)
        vo.set_crew_list(self.v, r"\\server\share\crew.pdf")
        self.assertEqual(self.state(self.v), vo.COMPLETED)
        vo.clear_crew_list(self.v)
        self.assertEqual(self.state(self.v), vo.NEEDS_COMPLETION)

    def test_external_file_never_touched_and_open_handling(self):
        import tempfile
        from unittest import mock
        path = Path(tempfile.mkdtemp()) / "كشف.pdf"
        path.write_bytes(b"%PDF-1.4 crew")
        before = (path.read_bytes(), path.stat().st_mtime)
        vo.set_crew_list(self.v, str(path))
        calls = []
        with mock.patch.object(vo.subprocess, "Popen", lambda cmd, *a, **k: calls.append(cmd)), \
                mock.patch.object(vo.os, "startfile", lambda p: calls.append(p), create=True):
            vo.open_crew_list(self.v)
        self.assertEqual(len(calls), 1); self.assertIn(str(path), str(calls[0]))
        self.assertEqual((path.read_bytes(), path.stat().st_mtime), before)         # الملف لم يتغير
        self.assertEqual([p.name for p in path.parent.iterdir()], ["كشف.pdf"])       # ولم يُنسخ ولم يُنقل ولم يُعاد تسميته
        self.assertEqual(vo.crew_link_problem(str(path)), "")
        path.unlink()                                                               # الملف مفقود
        self.assertIn("غير موجود", vo.crew_link_problem(str(path)))
        with mock.patch.object(vo.subprocess, "Popen", lambda *a, **k: calls.append("x")):
            with self.assertRaises(AppError) as ctx:
                vo.open_crew_list(self.v)
        self.assertIn("تعذّر فتح كشف الطاقم", str(ctx.exception)); self.assertEqual(len(calls), 1)
        self.assertEqual(vo.get_voyage(self.v)["crew_list_link"], str(path))        # الرابط يبقى محفوظًا
        vo.set_crew_list(self.v, "https://server/crew.pdf")
        self.assertEqual(vo.crew_link_problem("https://server/crew.pdf"), "")        # روابط الإنترنت لا تُفحص
        with mock.patch.object(vo.webbrowser, "open", lambda url: True):
            vo.open_crew_list(self.v)
        with mock.patch.object(vo.webbrowser, "open", lambda url: False):
            with self.assertRaises(AppError):
                vo.open_crew_list(self.v)
        vo.clear_crew_list(self.v)
        with self.assertRaises(AppError):
            vo.open_crew_list(self.v)

    def test_data_warnings(self):
        s, e = datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16)                    # مدة 8 ساعات
        w = lambda h, m: vo.data_warnings(s, e, h, m)                                # noqa: E731
        self.assertEqual(w(None, None), [])                                          # لم تُدخَل ليست تنبيهًا
        self.assertEqual(w(5.0, 40.0), [])
        self.assertEqual(len(w(0.0, 0.0)), 2)                                        # صفران
        self.assertEqual(len(w(0.0, 10.0)), 2)                                       # صفر وتعارض
        self.assertEqual(len(w(5.0, 0.0)), 2)
        self.assertEqual(len(w(9.0, 40.0)), 1)                                       # أكبر من مدة الطلعة
        self.assertEqual(w(8.0, 40.0), [])
        v = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16), sea_hours="0", nautical_miles="0"), self.v)
        got = vo.get_voyage(self.v)
        self.assertEqual(len(got["warnings"]), 2)
        self.assertTrue(got["requirements"]["sea_hours"] and got["requirements"]["nautical_miles"])   # الصفر المُدخَل يستوفي المتطلب

    def test_permissions_audit_and_deleted(self):
        from app.database import AuditLog
        login("viewer")
        for call in (lambda: vo.set_crew_list(self.v, r"\\s\h\a.pdf"), lambda: vo.clear_crew_list(self.v)):
            with self.assertRaises(PermissionDenied):
                call()
        login("editor")
        vo.set_crew_list(self.v, r"\\s\h\a.pdf")
        vo.set_crew_list(self.v, r"\\s\h\a.pdf")                                      # نفس الرابط: بلا حدث
        vo.set_crew_list(self.v, r"\\s\h\b.pdf"); vo.clear_crew_list(self.v)
        login("admin")
        with Session() as s:
            actions = [a.action for a in s.query(AuditLog).filter_by(entity="voyage", entity_id=self.v).order_by(AuditLog.id)]
        self.assertEqual([a for a in actions if a.startswith("voyage_crew")], ["voyage_crew_set", "voyage_crew_change", "voyage_crew_clear"])
        vo.delete_voyage(self.v)
        with self.assertRaises(AppError):
            vo.set_crew_list(self.v, r"\\s\h\c.pdf")


class TestVoyageStats(VoyageBase):
    """إحصاءات الطلعات: إجماليات كل التاريخ مستقلة عن الفترة، وإحصاءات الفترة، والبيانات الناقصة، والتجميع الشهري."""

    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 6, 10, 12, 0)
        mk = lambda name, s, e, **kw: vo.save_voyage(self.data(s, e, name=name, **kw))               # noqa: E731
        # 2025: طلعة مكتملة الأرقام. 2026-01: ناقصة الأميال. 2026-05-31 → 06-01 تمتد عبر شهرين. 2026-06-20 قادمة.
        self.a = mk("أ", datetime(2025, 3, 5, 8), datetime(2025, 3, 5, 16), sea_hours="6", nautical_miles="50")
        self.b = mk("ب", datetime(2026, 1, 10, 8), datetime(2026, 1, 10, 16), sea_hours="4")
        self.c = mk("ج", datetime(2026, 5, 31, 20), datetime(2026, 6, 1, 6), sea_hours="0", nautical_miles="10")
        self.d = mk("د", datetime(2026, 6, 20, 8), datetime(2026, 6, 20, 16))
        self.e = mk("هـ", datetime(2026, 6, 5, 8), datetime(2026, 6, 5, 16), sea_hours="2.5", nautical_miles="12.5")
        self.complete(self.e, report=True, crew=True)                                               # مكتملة

    def stats(self, period="all", **kw):
        return vo.statistics(period, now=self.now, **kw)

    def test_lifetime_independent_of_period(self):
        base = self.stats("all")["lifetime"]
        self.assertEqual((base["count"], base["hours"], base["miles"]), (5, 12.5, 72.5))
        for period in ("this_year", "last_year", "last_30", "last_90", "last_6m"):
            self.assertEqual(self.stats(period)["lifetime"], base, period)                          # لا تتغير مع الفلتر
        self.assertEqual(self.stats("custom", custom_from=date(2026, 6, 1), custom_to=date(2026, 6, 30))["lifetime"], base)

    def test_period_filters(self):
        count = lambda p, **kw: self.stats(p, **kw)["period"]["count"]                              # noqa: E731
        self.assertEqual(count("all"), 5)
        self.assertEqual(count("this_year"), 4)                                                      # ب ج د هـ (ويشمل القادمة في نفس السنة)
        self.assertEqual(count("last_year"), 1)                                                      # أ
        self.assertEqual(count("last_30"), 2)                                                        # ج (05-31) وهـ (06-05): بدايات حتى اليوم
        self.assertEqual(count("last_90"), 2)                                                        # من 03-13: ج هـ
        self.assertEqual(count("last_6m"), 3)                                                        # من 2025-12-10: ب ج هـ
        self.assertEqual(count("custom", custom_from=date(2026, 6, 1), custom_to=date(2026, 6, 30)), 2)   # هـ د
        self.assertEqual(count("custom", custom_from=date(2026, 6, 20)), 1)                         # فتح من جهة واحدة
        with self.assertRaises(AppError):
            self.stats("custom", custom_from=date(2026, 6, 30), custom_to=date(2026, 6, 1))
        with self.assertRaises(AppError):
            self.stats("nope")

    def test_period_totals_states_and_missing_data(self):
        p = self.stats("this_year")["period"]
        self.assertEqual((p["hours"], p["miles"]), (6.5, 22.5))                                      # ب 4 + ج 0 + هـ 2.5؛ ج 10 + هـ 12.5
        self.assertEqual(p["by_state"], {vo.UPCOMING: 1, vo.ONGOING: 0, vo.NEEDS_COMPLETION: 2, vo.COMPLETED: 1})
        self.assertEqual((p["missing_hours"], p["missing_miles"]), (0, 1))                           # ب بلا أميال؛ القادمة د لا تُعدّ ناقصة
        life = self.stats("all")["lifetime"]
        self.assertEqual((life["missing_hours"], life["missing_miles"]), (0, 1))
        z = vo.save_voyage(self.data(datetime(2026, 2, 1, 8), datetime(2026, 2, 1, 16), name="صفر", sea_hours="0", nautical_miles="0"))
        self.assertEqual(self.stats("all")["lifetime"]["missing_hours"], 0)                          # الصفر المُدخَل ليس ناقصًا
        n = vo.save_voyage(self.data(datetime(2026, 2, 2, 8), datetime(2026, 2, 2, 16), name="ناقصة"))
        life = self.stats("all")["lifetime"]
        self.assertEqual((life["missing_hours"], life["missing_miles"]), (1, 2))
        self.assertEqual(life["hours"], 12.5)                                                       # الناقص لا يضيف صفرًا لكنه لا يغيّر المجموع

    def test_monthly_aggregation_counts_each_voyage_once(self):
        monthly = {m["key"]: m for m in self.stats("this_year")["monthly"]}
        self.assertEqual(list(monthly), ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])   # تُعبّأ الأشهر الفارغة
        self.assertEqual((monthly["2026-05"]["count"], monthly["2026-06"]["count"]), (1, 2))        # ج في شهر بدايتها فقط
        self.assertEqual(sum(m["count"] for m in monthly.values()), 4)
        self.assertEqual(monthly["2026-06"]["hours"], 2.5); self.assertEqual(monthly["2026-05"]["miles"], 10.0)
        self.assertEqual(monthly["2026-03"]["count"], 0)
        self.assertEqual(sum(m["count"] for m in self.stats("all")["monthly"]), 5)

    def test_category_and_state_distribution_and_deleted_excluded(self):
        other = sv.lookup_add("voyage_category", "اختبار")
        vo.save_voyage(self.data(datetime(2026, 4, 1, 8), datetime(2026, 4, 1, 16), name="و", category_id=other))
        st = self.stats("all")
        self.assertEqual(dict(st["by_category"]), {"تدريب": 5, "اختبار": 1})
        self.assertEqual(st["by_category"][0], ("تدريب", 5))
        self.assertEqual(sum(n for _l, n in st["by_state"]), 6)
        vo.delete_voyage(self.a)                                                                     # المحذوفة لا تُحسب
        self.assertEqual(self.stats("all")["lifetime"]["count"], 5)
        self.assertEqual(self.stats("last_year")["period"]["count"], 0)

    def test_query_count_constant(self):
        from sqlalchemy import event
        def count():
            n = [0]
            hook = lambda *_a: n.__setitem__(0, n[0] + 1)                                            # noqa: E731
            event.listen(engine, "before_cursor_execute", hook)
            try:
                self.stats("all")
            finally:
                event.remove(engine, "before_cursor_execute", hook)
            return n[0]
        few = count()
        for i in range(30):
            vo.save_voyage(self.data(datetime(2026, 3, 1, 8), datetime(2026, 3, 1, 16), name=f"ز{i}", sea_hours="1"))
        self.assertEqual(few, count())


class TestVoyageNoticesAndGuard(VoyageBase):
    """تنبيهات الطلعات (قريبة / تحتاج استكمال) + حماية الحذف على مستوى الجلسة."""

    def setUp(self):
        scopehelper.see_all(self)
        super().setUp()
        self.now = clock.now()                                                    # المسار الكامل للإشعارات يستعمل الساعة الفعلية

    def texts(self):
        return [n["text"] for n in sv.notifications() if n["kind"] == "voyage"]

    def test_notices_once_and_follow_state(self):
        day = timedelta(days=1)
        soon = vo.save_voyage(self.data(self.now + day, self.now + day + timedelta(hours=8), name="قريبة"))
        far = vo.save_voyage(self.data(self.now + 10 * day, self.now + 10 * day + timedelta(hours=8), name="بعيدة"))
        ended = vo.save_voyage(self.data(self.now - 3 * day, self.now - 3 * day + timedelta(hours=8), name="منتهية"))
        self.assertEqual(vo.generate_notices(self.now), 2)                         # القريبة والمنتهية فقط
        self.assertEqual(vo.generate_notices(self.now), 0)                         # مرة لكل طلعة ونوع
        texts = self.texts()
        self.assertEqual(len(texts), 2)
        self.assertTrue(any("«قريبة»" in t and "تبدأ غدًا" in t for t in texts))
        self.assertTrue(any("«منتهية»" in t and "الناقص: تقرير النجاح، كشف الطاقم، ساعات الإبحار، الأميال البحرية" in t for t in texts))
        unread = lambda: sum(1 for n in sv.notifications() if n["unread"])         # noqa: E731
        self.assertEqual(sv.notification_count(), unread())
        vo.save_voyage(self.data(self.now - 3 * day, self.now - 3 * day + timedelta(hours=8), name="منتهية", sea_hours="5", nautical_miles="40"), ended)
        self.complete(ended)                                                       # اكتملت: يزول التنبيه
        self.assertEqual(len(self.texts()), 1)
        vo.delete_voyage(soon)                                                     # المحذوفة تختفي
        self.assertEqual(self.texts(), [])
        self.assertEqual(vo.generate_notices(self.now), 0)
        vo.delete_voyage(far)

    def test_notice_wording_updates_with_missing_items(self):
        ended = vo.save_voyage(self.data(self.now - timedelta(days=2), self.now - timedelta(days=2) + timedelta(hours=8), sea_hours="5"))
        vo.generate_notices(self.now)
        self.assertIn("الناقص: تقرير النجاح، كشف الطاقم، الأميال البحرية", self.texts()[0])      # النص يعكس الحالة الحالية
        self.complete(ended)
        self.assertIn("الناقص: الأميال البحرية", self.texts()[0])

    def test_delete_guard_in_session_layer(self):
        from app.database import Voyage
        vid = vo.save_voyage(self.data())
        login("editor")
        with self.assertRaises(PermissionDenied):                                  # تجاوز الخدمة: تحويل إلى محذوفة مباشرة
            with Session() as s, s.begin():
                s.get(Voyage, vid).is_deleted = True
        with self.assertRaises(PermissionDenied):                                  # أو حذف فعلي
            with Session() as s, s.begin():
                s.delete(s.get(Voyage, vid))
        with Session() as s, s.begin():                                            # بقية التعديلات العادية لا تتأثر
            s.get(Voyage, vid).notes = "تعديل"
        login("viewer")
        with self.assertRaises(PermissionDenied):
            with Session() as s, s.begin():
                s.get(Voyage, vid).is_deleted = True
        login("admin")
        with Session() as s:
            self.assertFalse(s.get(Voyage, vid).is_deleted)
        vo.delete_voyage(vid)                                                      # المدير يحذف
        with Session() as s:
            self.assertTrue(s.get(Voyage, vid).is_deleted)


class TestVoyageSeaData(VoyageBase):
    """تسجيل ساعات الإبحار والأميال بعد انتهاء الطلعة (دون المساس ببقية بياناتها)."""

    def setUp(self):
        super().setUp()
        self.v = vo.save_voyage(self.data(datetime(2026, 6, 1, 8), datetime(2026, 6, 1, 16)))
        self.complete(self.v, report=True, crew=True)                              # ينقصها الساعات والأميال فقط

    def test_register_edit_and_clear(self):
        self.assertEqual(self.state(self.v), vo.NEEDS_COMPLETION)
        vo.set_sea_data(self.v, "6,5", "")                                          # الساعات فقط: ما زالت ناقصة
        v = vo.get_voyage(self.v, self.now)
        self.assertEqual((v["sea_hours"], v["nautical_miles"]), (6.5, None)); self.assertEqual(v["state"]["key"], vo.NEEDS_COMPLETION)
        vo.set_sea_data(self.v, "6.5", "40")
        self.assertEqual(self.state(self.v), vo.COMPLETED)                          # اكتملت الأربعة: تتحدث الحالة تلقائيًا
        vo.set_sea_data(self.v, "7", "45.5")                                         # تعديل لاحق
        v = vo.get_voyage(self.v, self.now)
        self.assertEqual((v["sea_hours"], v["nautical_miles"]), (7.0, 45.5))
        vo.set_sea_data(self.v, "0", "0")                                            # الصفر مُدخَل ويستوفي المتطلب
        self.assertEqual(self.state(self.v), vo.COMPLETED)
        vo.set_sea_data(self.v, "", "")                                              # الفراغ = لم تُدخَل
        v = vo.get_voyage(self.v, self.now)
        self.assertEqual((v["sea_hours"], v["nautical_miles"]), (None, None)); self.assertEqual(v["state"]["key"], vo.NEEDS_COMPLETION)

    def test_validation_and_other_fields_untouched(self):
        for bad in (("-1", "5"), ("5", "abc"), ("x", "")):
            with self.assertRaises(AppError):
                vo.set_sea_data(self.v, *bad)
        self.assertIsNone(vo.get_voyage(self.v)["sea_hours"])
        before = vo.get_voyage(self.v)
        vo.set_sea_data(self.v, "5", "30")
        after = vo.get_voyage(self.v)
        for key in ("name", "category_id", "topic", "start_at", "end_at", "notes", "crew_list_link", "success_report_id"):
            self.assertEqual(before[key], after[key], key)                          # لا تغيير في أي حقل آخر
        self.assertEqual(vo.data_warnings(after["start_at"], after["end_at"], 9.0, 30.0)[0], "ساعات الإبحار أكبر من مدة الطلعة بين البداية والنهاية.")

    def test_audit_permissions_and_deleted(self):
        from app.database import AuditLog
        login("viewer")
        with self.assertRaises(PermissionDenied):
            vo.set_sea_data(self.v, "5", "30")
        login("editor")
        vo.set_sea_data(self.v, "5", "30"); vo.set_sea_data(self.v, "5", "30")       # الثانية بلا تغيير: بلا حدث
        vo.set_sea_data(self.v, "6", "30")
        login("admin")
        with Session() as s:
            events = s.query(AuditLog).filter_by(entity="voyage", entity_id=self.v, action="voyage_update").order_by(AuditLog.id).all()
        self.assertEqual(len(events), 2)
        self.assertIn("ساعات الإبحار", events[0].details); self.assertIn("5", events[1].details)
        vo.delete_voyage(self.v)
        with self.assertRaises(AppError):
            vo.set_sea_data(self.v, "1", "1")


class TestMultiEntitiesAndReceivedTime(Base5):
    """الجهات المتعددة (الوارد إليها / الصادر إليها) ووقت الاستلام للمكاتبات والإشارات."""

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (sv.lookup_add("entity", n) for n in ("جهة أ", "جهة ب", "جهة ج"))

    def ents(self, rid, kind="correspondence"):
        return sv.record_entity_ids(kind, rid)

    def test_incoming_directed_multiple(self):
        for kind in ("correspondence", "signal"):
            rid = sv.save(rec("وارد", f"D-{kind}", directed_entity_ids=[self.a, self.b]), None, ATT, [], kind)
            self.assertEqual(self.ents(rid, kind)["directed"], [self.a, self.b])
            self.assertEqual(sv.get(rid, kind).directed_entity_id, self.a)                         # العمود القديم = أول جهة
            self.assertEqual(reports.search_records(reports.Filters(), kind).wf[rid].directed, "جهة أ، جهة ب")
            sv.save(rec("وارد", f"D-{kind}", directed_entity_ids=[self.c, self.a]), rid, [], [], kind)   # تعديل: استبدال وترتيب
            self.assertEqual(self.ents(rid, kind)["directed"], [self.c, self.a])
            sv.save(rec("وارد", f"D-{kind}", directed_entity_ids=[]), rid, [], [], kind)                  # إزالة الكل
            self.assertEqual(self.ents(rid, kind)["directed"], []); self.assertIsNone(sv.get(rid, kind).directed_entity_id)

    def test_outgoing_recipients_multiple_display_search_filter(self):
        rid = sv.save(rec("صادر", "O1", recipient_entity_ids=[self.a, self.b]), None, ATT, [])
        self.assertEqual(sv.get(rid).party, "جهة أ، جهة ب")                                            # الاسم المعروض = كل الجهات
        self.assertEqual(sv.get(rid).recipient_entity_id, self.a)
        total = lambda **kw: reports.search_records(reports.Filters(**kw), "correspondence").total      # noqa: E731
        self.assertEqual(total(outgoing_entity_id=self.a), 1); self.assertEqual(total(outgoing_entity_id=self.b), 1)
        self.assertEqual(total(outgoing_entity_id=self.c), 0)                                           # التصفية بأي جهة من الجهات
        self.assertEqual(total(recipient_entity_id=self.b), 1)
        self.assertEqual([r.id for r in sv.search("جهة ب")], [rid])                                    # والبحث بالاسم
        self.assertEqual(reports.search_records(reports.Filters(), "correspondence").wf[rid].recipients, ["جهة أ", "جهة ب"])
        sv.lookup_update("entity", self.b, "جهة ب (جديد)")                                              # إعادة تسمية جهة تحدّث الاسم المعروض
        self.assertEqual(sv.get(rid).party, "جهة أ، جهة ب (جديد)")
        sv.save(rec("صادر", "O1", recipient_entity_ids=[self.c]), rid, [], [])
        self.assertEqual((sv.get(rid).party, total(outgoing_entity_id=self.a)), ("جهة ج", 0))

    def test_legacy_single_keys_still_work_and_hidden_directed_kept(self):
        rid = sv.save(rec("صادر", "O2", recipient_entity_id=self.a, directed_entity_id=self.b), None, ATT, [])
        self.assertEqual(self.ents(rid), {"directed": [], "recipient": [self.a]})                       # «الوارد إليها» لا تنطبق على الصادر
        self.assertEqual(sv.get(rid).directed_entity_id, self.b)                                        # والمخزَّن القديم لا يُمس
        sv.save(rec("صادر", "O2", recipient_entity_ids=[self.a, self.c]), rid, [], [])
        self.assertEqual(sv.get(rid).directed_entity_id, self.b)
        inc = sv.save(rec("وارد", "I1", directed_entity_id=self.a), None, ATT, [])                      # المفتاح المفرد القديم للوارد
        self.assertEqual(self.ents(inc)["directed"], [self.a])

    def test_inactive_entity_rules_and_validation(self):
        old = sv.save(rec("وارد", "I2", directed_entity_ids=[self.a, self.b]), None, ATT, [])
        sv.lookup_set_active("entity", self.b, False)
        sv.save(rec("وارد", "I2", directed_entity_ids=[self.a, self.b], notes="تعديل"), old, [], [])    # الموقوفة المحفوظة تبقى
        with self.assertRaises(AppError):
            sv.save(rec("وارد", "I3", directed_entity_ids=[self.b]), None, ATT, [])                     # لا تُضاف جهة موقوفة لسجل جديد
        with self.assertRaises(AppError):
            sv.save(rec("وارد", "I4", directed_entity_ids=[99999]), None, ATT, [])
        self.assertEqual(self.ents(old)["directed"], [self.a, self.b])

    def test_audit_records_entity_changes(self):
        from app.database import AuditLog
        rid = sv.save(rec("وارد", "I5", directed_entity_ids=[self.a]), None, ATT, [])
        sv.save(rec("وارد", "I5", directed_entity_ids=[self.a, self.b]), rid, [], [])
        with Session() as s:
            last = s.query(AuditLog).filter_by(entity="correspondence", entity_id=rid).order_by(AuditLog.id.desc()).first()
        self.assertIn("الجهات الوارد إليها", last.details); self.assertIn("جهة ب", last.details)

    def test_received_time(self):
        from datetime import time as t
        day = datetime(2026, 6, 1)
        rid = sv.save(rec("وارد", "T1", received_at=day, received_time=t(9, 30)), None, ATT, [])
        self.assertEqual(sv.get(rid).received_time, t(9, 30))
        old = sv.save(rec("وارد", "T2", received_at=day), None, ATT, [])                               # بلا وقت: يبقى غير معلوم
        self.assertIsNone(sv.get(old).received_time)
        sv.save(rec("وارد", "T2", received_at=day, notes="تعديل"), old, [], [])
        self.assertIsNone(sv.get(old).received_time)                                                    # لا وقت افتراضي مضلل
        sv.save(rec("وارد", "T2", received_at=day, received_time=t(0, 0)), old, [], [])
        self.assertEqual(sv.get(old).received_time, t(0, 0))                                            # منتصف الليل المُدخَل صراحةً يُحفظ
        sv.save(rec("وارد", "T1", received_at=day, received_time=None), rid, [], [])
        self.assertIsNone(sv.get(rid).received_time)                                                    # ويمكن مسحه
        out = sv.save(rec("صادر", "T3", received_time=t(8, 0)), None, ATT, [])
        self.assertIsNone(sv.get(out).received_time)                                                    # الصادر بلا استلام
        with self.assertRaises(AppError):
            sv.save(rec("وارد", "T4", received_at=day, received_time="09:30"), None, ATT, [])           # نوع غير صحيح
        sig = sv.save(rec("وارد", "T5", received_at=day, received_time=t(14, 5)), None, ATT, [], "signal")
        self.assertEqual(sv.get(sig, "signal").received_time, t(14, 5))


class TestVisits(Base5):
    def setUp(self):
        scopehelper.see_all(self)
        super().setUp()
        self.company = sv.lookup_add("company", "شركة الأمل")
        self.branch = sv.lookup_add("branch", "فرع 1")
        self.branch2 = sv.lookup_add("branch", "فرع 2")
        self.dept = sv.lookup_add("department", "قسم 1")
        self.today = clock.now().date()

    def visit(self, start=None, end=None, **kw):
        start = start or self.today
        data = {"company_id": self.company, "subject": "إصلاح مولد", "start_date": start, "end_date": end or start}
        data.update(kw)
        targets = data.pop("targets", {"branch": [self.branch]})
        return vs.save_visit(data, None, targets)

    def test_seed_default_types_once(self):
        vs.seed_defaults(); vs.seed_defaults()
        self.assertEqual(len(sv.lookup_list("visit_type")), 2)
        self.assertEqual({t.name for t in sv.lookup_list("visit_type")}, set(vs.DEFAULT_TYPES))

    def test_companies_are_separate_from_entities(self):
        self.assertEqual({c.name for c in sv.lookup_list("company")}, {"شركة الأمل"})
        self.assertEqual(sv.lookup_list("entity"), [])
        with self.assertRaises(AppError):
            sv.lookup_add("company", "شركة الأمل")                             # الاسم فريد

    def test_validation_and_multiple_targets(self):
        for bad in ({"subject": ""}, {"company_id": None}, {"end_date": self.today - timedelta(days=1)}, {"targets": {}}):
            with self.assertRaises(AppError):
                self.visit(**bad)
        vid = self.visit(targets={"branch": [self.branch, self.branch2], "department": [self.dept]})
        v = vs.get_visit(vid)
        self.assertEqual(len(v["targets"]), 3)
        self.assertIn("فرع 1", v["scope"]); self.assertIn("قسم 1", v["scope"])
        gid = self.visit(is_general=True, targets={"branch": [self.branch]})     # عامة: تُهمل الأفرع
        g = vs.get_visit(gid)
        self.assertTrue(g["is_general"]); self.assertEqual(g["targets"], []); self.assertEqual(g["scope"], "زيارة عامة")
        vs.save_visit({"company_id": self.company, "subject": "جديد", "start_date": self.today, "end_date": self.today},
                      vid, {"branch": [self.branch2]})                           # التعديل يستبدل الأهداف
        self.assertEqual([t["name"] for t in vs.get_visit(vid)["targets"]], ["فرع 2"])

    def test_state_calculation(self):
        d = date(2026, 6, 10)
        st = lambda a, b, rep=False, today=d: vs.visit_state(a, b, rep, today)["key"]                    # noqa: E731
        self.assertEqual(st(date(2026, 6, 20), date(2026, 6, 21)), vs.UPCOMING)
        self.assertEqual(vs.visit_state(date(2026, 6, 20), date(2026, 6, 21), False, d)["days"], 10)
        self.assertEqual(st(d, d), vs.TODAY)
        self.assertEqual(st(date(2026, 6, 8), date(2026, 6, 12)), vs.ONGOING)
        self.assertEqual(st(date(2026, 6, 1), date(2026, 6, 5)), vs.NEEDS_REPORT)
        self.assertEqual(st(date(2026, 6, 1), date(2026, 6, 5), True), vs.COMPLETED)

    def test_link_rules(self):
        vid = self.visit()
        inc, out = self.mk(number="V1"), self.mk("صادر", "V2")
        vs.link_record(vid, "correspondence", inc)
        with self.assertRaises(AppError):
            vs.link_record(vid, "correspondence", inc)                          # نفس السجل بنفس الدور
        vs.link_record(vid, "correspondence", out)
        vs.link_record(vid, "correspondence", out, vs.ROLE_REPORT)             # نفس السجل بدور مختلف مسموح
        with self.assertRaises(AppError):
            vs.link_record(vid, "correspondence", out, vs.ROLE_REPORT)
        with self.assertRaises(AppError):
            vs.link_record(vid, "correspondence", inc, vs.ROLE_REPORT)         # تقرير النجاح يجب أن يكون صادرًا
        sig = self.mk(number="V3", kind="signal")
        vs.link_record(vid, "signal", sig)                                      # إشارة أيضًا
        self.assertEqual(len(vs.get_visit(vid)["records"]), 3)
        self.assertEqual([x["visit_id"] for x in vs.visits_of_record("correspondence", inc)], [vid])
        self.assertEqual([x["visit_id"] for x in vs.visits_of_record("signal", sig)], [vid])

    def test_report_closes_and_reverts_when_removed(self):
        vid = self.visit(self.today - timedelta(days=10), self.today - timedelta(days=8))      # انتهت بالفعل
        key = lambda: vs.get_visit(vid)["state"]["key"]                                         # noqa: E731
        self.assertEqual(key(), vs.NEEDS_REPORT)                                               # لا تقرير: تحتاج تقريرًا
        out = self.mk("صادر", "R1")
        vs.link_record(vid, "correspondence", out, vs.ROLE_REPORT)
        self.assertEqual(key(), vs.COMPLETED)
        vs.unlink_record(vid, "correspondence", out, vs.ROLE_REPORT)                          # إلغاء الربط
        self.assertEqual(key(), vs.NEEDS_REPORT)
        vs.link_record(vid, "correspondence", out, vs.ROLE_REPORT)
        self.assertEqual(key(), vs.COMPLETED)
        sv.soft_delete(out)                                                                    # حذف التقرير نفسه
        self.assertEqual(key(), vs.NEEDS_REPORT)

    def test_soft_delete_visit_keeps_records_and_links(self):
        vid = self.visit()
        inc = self.mk(number="S1")
        vs.link_record(vid, "correspondence", inc)
        vs.delete_visit(vid)
        self.assertEqual(vs.list_visits(), [])                                                 # تختفي من العرض الطبيعي
        self.assertEqual([v["id"] for v in vs.list_visits(include_deleted=True)], [vid])
        self.assertEqual(vs.visits_of_record("correspondence", inc), [])
        self.assertEqual([r.id for r in sv.search("S1")], [inc])                                # المكاتبة لم تتأثر
        with Session() as s:
            from app.database import Visit, VisitRecord
            self.assertTrue(s.get(Visit, vid).is_deleted)                                       # لم تُحذف الصفوف فعليًا
            self.assertEqual(s.query(VisitRecord).filter_by(visit_id=vid).count(), 1)
        with self.assertRaises(AppError):
            vs.link_record(vid, "correspondence", inc, vs.ROLE_REPORT)                          # لا ربط بزيارة محذوفة

    def test_visit_notices_generated_once_and_follow_state(self):
        texts = lambda: [n["text"] for n in sv.notifications() if n["kind"] == "visit"]                  # noqa: E731
        day = timedelta(days=1)
        soon = self.visit(self.today + 2 * day, self.today + 3 * day)                                     # بعد يومين
        far = self.visit(self.today + 10 * day, self.today + 11 * day)                                    # بعيدة: بلا تنبيه
        self.assertEqual(vs.generate_notices(self.today), 1)
        self.assertEqual(vs.generate_notices(self.today), 0)                                              # مرة واحدة لكل زيارة ونوع
        self.assertEqual(len(texts()), 1)
        self.assertIn("بعد 2 أيام", texts()[0]); self.assertIn("شركة الأمل", texts()[0]); self.assertIn("فرع 1", texts()[0])
        vs.save_visit({"company_id": self.company, "subject": "إصلاح", "start_date": self.today, "end_date": self.today},
                      soon, {"branch": [self.branch]})                                                    # حان موعدها
        self.assertEqual(texts(), [])                                                                      # تنبيه «قريبة» انتهى
        self.assertEqual(vs.generate_notices(self.today), 1)                                              # وتنبيه «اليوم» نشأ
        self.assertIn("موعدها اليوم", texts()[0])
        vs.delete_visit(soon)                                                                              # الحذف الناعم يخفي تنبيهاتها
        self.assertEqual(texts(), [])
        vs.delete_visit(far)

    def test_needs_report_notice_follows_report(self):
        texts = lambda: [n["text"] for n in sv.notifications() if n["kind"] == "visit"]                  # noqa: E731
        vid = self.visit(self.today - timedelta(days=5), self.today - timedelta(days=3))
        self.assertEqual(vs.generate_notices(self.today), 1)
        self.assertIn("لم يُسجَّل تقرير نجاحها", texts()[0]); self.assertIn("فرع 1", texts()[0])
        unread = lambda: sum(1 for n in sv.notifications() if n["unread"])                                # noqa: E731
        self.assertEqual(sv.notification_count(), unread())
        out = self.mk("صادر", "RPT")
        vs.link_record(vid, "correspondence", out, vs.ROLE_REPORT)
        self.assertEqual(texts(), [])                                                                      # سُجّل التقرير: يزول التنبيه
        self.assertEqual(vs.generate_notices(self.today), 0)
        vs.unlink_record(vid, "correspondence", out, vs.ROLE_REPORT)
        self.assertEqual(len(texts()), 1)                                                                  # عاد التنبيه
        self.assertEqual(sv.notification_count(), unread())
        sv.mark_notification_read([n["id"] for n in sv.notifications() if n["kind"] == "visit"][0])        # تعليم فردي يعمل معه
        self.assertEqual(sv.notification_count(), unread())

    def test_summary_indicators_match_lists(self):
        day = timedelta(days=1)
        a = self.visit(self.today + 5 * day, self.today + 6 * day)                 # قادمة (بعيدة)
        b = self.visit(self.today + 2 * day, self.today + 2 * day)                 # قادمة قريبة (تحتاج متابعة)
        c = self.visit(self.today, self.today)                                    # اليوم
        d = self.visit(self.today - day, self.today + day)                        # جارية
        e = self.visit(self.today - 5 * day, self.today - 4 * day)                # انتهت بلا تقرير
        f = self.visit(self.today - 9 * day, self.today - 8 * day)                # مكتملة
        vs.link_record(f, "correspondence", self.mk("صادر", "SUM1"), vs.ROLE_REPORT)
        sm = vs.summary()
        ids = lambda key: [v["id"] for v in sm[key]]                              # noqa: E731
        self.assertEqual(ids("upcoming"), [c, b, a])                              # الأقرب أولًا (اليوم ثم الأقرب)
        self.assertEqual(ids("ongoing"), [d])
        self.assertEqual(ids("needs_report"), [e])
        self.assertEqual(ids("completed"), [f])
        self.assertEqual(sorted(ids("followup")), sorted([b, c, d, e]))           # البعيدة والمكتملة لا تحتاج متابعة
        self.assertEqual(sm["nearest"]["id"], c)
        vs.delete_visit(c)
        self.assertEqual(vs.summary()["nearest"]["id"], b)                        # المحذوفة لا تُحسب
        for v in (a, b, d, e, f):
            vs.delete_visit(v)
        self.assertIsNone(vs.summary()["nearest"])

    def _count_queries(self, fn):
        from sqlalchemy import event
        n = [0]
        def hook(*_a):
            n[0] += 1
        event.listen(engine, "before_cursor_execute", hook)
        try:
            fn()
        finally:
            event.remove(engine, "before_cursor_execute", hook)
        return n[0]

    def test_visits_queries_do_not_grow_with_count(self):
        """الأداء على السيرفر: عدد الاستعلامات ثابت تقريبًا مهما زاد عدد الزيارات (بدون N+1)."""
        for i in range(3):
            vid = self.visit(subject=f"زيارة {i}", targets={"branch": [self.branch], "department": [self.dept]})
            vs.link_record(vid, "correspondence", self.mk(number=f"Q{i}"))
        few = self._count_queries(vs.list_visits)
        for i in range(3, 25):
            vid = self.visit(subject=f"زيارة {i}", targets={"branch": [self.branch], "department": [self.dept]})
            vs.link_record(vid, "correspondence", self.mk(number=f"Q{i}"))
        many = self._count_queries(vs.list_visits)
        self.assertEqual(few, many)
        self.assertLess(many, 25)
        self.assertEqual(self._count_queries(vs.summary), many)

    def test_notifications_queries_do_not_grow_with_events(self):
        b = sv.lookup_add("branch", "ب")
        for i in range(3):
            self.mk(number=f"E{i}", response_required=True, tasks={"response": {"branch": [b]}})
        login("editor")
        few = self._count_queries(lambda: (sv.notification_count(), sv.notifications()))
        login("admin")
        for i in range(3, 30):
            self.mk(number=f"E{i}", response_required=True, tasks={"response": {"branch": [b]}})
        login("editor")
        many = self._count_queries(lambda: (sv.notification_count(), sv.notifications()))
        login("admin")
        self.assertEqual(few, many)                                              # لا استعلام لكل إشعار

    def test_permissions(self):
        vid = self.visit()
        login("viewer")
        with self.assertRaises(PermissionDenied):
            self.visit()
        with self.assertRaises(PermissionDenied):
            vs.link_record(vid, "correspondence", 1)
        self.assertEqual(len(vs.list_visits()), 1)                                              # المشاهدة مسموحة
        login("editor")
        self.visit()                                                                            # المحرر يضيف
        with self.assertRaises(PermissionDenied):
            vs.delete_visit(vid)                                                                # الحذف للمدير
        login("admin")


if __name__ == "__main__":
    unittest.main()
