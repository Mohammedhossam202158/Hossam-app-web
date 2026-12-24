"""المرحلة 8 (الخطة الجديدة): مراجعة نهائية — سلامة القاعدة والترحيل من أقدم نسخة، عدم فقد البيانات، عدم تكرار المستلمين، حدود مهلة التأكيد،
مصفوفة الصلاحيات، نطاق الرؤية (فرع/شخص/عمل إضافي)، تسجيل من أكّد، تشغيل كل الصفحات لكل دور، وأداء الصفحات على بيانات أكبر."""
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(tempfile.mkdtemp(prefix="corr_test_")) / "data"))

from app import dist_rules, migrations  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestFullMigrationChain(unittest.TestCase):
    """قاعدة بأقدم هيكل (قبل أي ترحيل) تُرحَّل إلى آخر نسخة دون فقد أي سجل أو مرفق."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chain_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(0, self.tmp)
        conn = sqlite3.connect(self.db)
        for i in range(1, 6):
            conn.execute("INSERT INTO correspondence (type, number, date, title, created_at) VALUES (?, ?, '2025-01-0%d', ?, '2025-01-01 00:00:00')"
                         % i if False else "INSERT INTO correspondence (type, number, date, title, created_at) VALUES (?, ?, ?, ?, '2025-01-01 00:00:00')",
                         ("وارد" if i % 2 else "صادر", f"N{i}", f"2025-01-0{i}", f"موضوع قديم {i}"))
        conn.execute("INSERT INTO attachments (correspondence_id, file_name, file_path, created_at) VALUES (1, 'قديم.pdf', 'C:\\\\old\\\\a.pdf', '2025-01-01 00:00:00')")
        conn.commit(); conn.close()

    def test_chain_to_latest_keeps_everything_and_passes_integrity(self):
        backup = migrations.run(self.db, self.tmp / "b")
        self.assertIsNotNone(backup)                                                    # نسخة احتياطية قبل الترحيل
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        titles = [r[0] for r in conn.execute("SELECT title FROM correspondence ORDER BY id")]
        self.assertEqual(titles, [f"موضوع قديم {i}" for i in range(1, 6)])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM correspondence").fetchone()[0], 5)
        names = {r[0] for r in conn.execute("SELECT file_name FROM correspondence_attachments")} if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='correspondence_attachments'").fetchone() else set()
        self.assertTrue(names == {"قديم.pdf"} or conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0] == 1)
        conn.close()
        self.assertIsNone(migrations.run(self.db, self.tmp / "b2"))                    # إعادة التشغيل آمنة (لا ترحيل جديد)

    def test_latest_is_23_and_every_step_exists(self):
        self.assertEqual(migrations.LATEST, 28)
        self.assertEqual(sorted(migrations.STEPS), list(range(1, migrations.LATEST + 1)))


class TestNoDeadline(unittest.TestCase):
    """الخطة النهائية 3.1: لا مهلة. المتابعة تبدأ لكل مستلم فور إضافته (من وقته هو)، ولا يوجد «تأخر»."""
    D = datetime(2026, 12, 1, 9, 0)

    def ev(self, now, events=(), days=2):
        return dist_rules.evaluate_target(self.D, events, now, days)

    def test_needs_confirmation_from_the_moment_of_adding(self):
        for now in (self.D, self.D + timedelta(seconds=1), self.D + timedelta(days=2), self.D + timedelta(days=30)):
            r = self.ev(now)
            self.assertEqual((r["state"], r["late"], r["due_at"], r["overdue_by"]), (dist_rules.NEW, False, None, None))
            self.assertEqual(r["waiting_for"], now - self.D)

    def test_opened_is_still_waiting_and_confirmed_is_done(self):
        later = self.D + timedelta(days=9)
        opened = self.ev(later, [("opened", "أحمد", self.D + timedelta(hours=1))])
        self.assertEqual((opened["state"], opened["state_label"]), (dist_rules.OPENED, "تم فتح المرفق ولم يتم تأكيد الاطلاع"))
        self.assertIsNotNone(opened["waiting_for"])
        done = self.ev(later, [("opened", "أحمد", self.D + timedelta(hours=1)), ("confirmed", "أحمد", self.D + timedelta(hours=2))])
        self.assertEqual((done["state"], done["waiting_for"]), (dist_rules.CONFIRMED, None))
        self.assertEqual(done["opened_at"], self.D + timedelta(hours=1))                # التاريخان منفصلان
        self.assertEqual(done["confirmed_at"], self.D + timedelta(hours=2))

    def test_old_setting_is_ignored(self):
        self.assertEqual(dist_rules.parse_due_days(10), 0)
        self.assertEqual(self.ev(self.D + timedelta(days=3), days=3), self.ev(self.D + timedelta(days=3), days=0))


try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text
    from sqlalchemy.exc import IntegrityError

    from app import clock, distribution as dist, security, services as sv, visits as vs, voyages as vo
    from app.database import Base, DistributionEvent, RecordTarget, Session, VoyageCategory
    from app.security import AppError, PermissionDenied

PW = "secret123"
ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class Base8(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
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
        self.b1, self.b2 = sv.lookup_add("branch", "فرع 1"), sv.lookup_add("branch", "فرع 2")
        self.p1 = sv.lookup_add("person", "أحمد", self.b1, rank="رائد", crew_category="officer", in_both=True)
        self.p2 = sv.lookup_add("person", "بلال", self.b1, rank="نقيب", crew_category="officer", in_both=True)
        self.p3 = sv.lookup_add("person", "كمال", self.b2, crew_category="enlisted", in_both=True)
        self.pos = sv.lookup_add("position", "رئيس الشعبة")
        sv.set_position_holders(self.pos, [self.p3])
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        sv.create_user("u_p2", "حساب بلال", PW, "editor", person_id=self.p2)
        sv.create_user("u_p3", "حساب كمال", PW, "viewer", person_id=self.p3)
        sv.create_user("u_b2", "حساب فرع 2", PW, "viewer", branch_id=self.b2)
        sv.create_user("editor1", "محرر", PW, "editor")
        sv.create_user("viewer1", "مشاهد", PW, "viewer")

    def as_user(self, username):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if username == "admin":                              # المدير يرى الكل بالاختيار «عرض جميع البيانات» (الافتراضي: ما يخص حسابه فقط)
            from app import viewscope
            viewscope.set_mode("all")

    def open_att(self, kind, rid):
        att_id = dist.record_attachments(kind, rid)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment(kind, rid, att_id)


class TestNoDuplicateRecipients(Base8):
    def test_duplicate_ids_in_input_create_one_row_each(self):
        rid = sv.save(rec(number="D1"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p1, self.p2], "branch": [self.b1, self.b1]})
        with Session() as s:
            rows = s.scalars(select(RecordTarget).where(RecordTarget.record_id == rid, RecordTarget.electronic.is_(True))).all()
        keys = [(t.target_type, t.target_id) for t in rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(sorted(keys), sorted([("person", self.p1), ("person", self.p2), ("branch", self.b1)]))
        sv.save(rec(number="D1"), rid, [], [], "correspondence", targets={"person": [self.p1, self.p2], "branch": [self.b1]})   # إعادة الحفظ
        page = dist.electronic_page()
        self.assertEqual(page["summary"]["total"], 3)

    def test_database_blocks_a_direct_duplicate(self):
        rid = sv.save(rec(number="D2"), None, ATT, [], "correspondence", targets={"person": [self.p1]})
        with self.assertRaises(IntegrityError):
            with Session() as s, s.begin():
                s.add(RecordTarget(kind="correspondence", record_id=rid, target_type="person", target_id=self.p1,
                                   electronic=True, dist_token="zz"))

    def test_electronic_page_never_repeats_a_recipient_under_a_record(self):
        rid = sv.save(rec(number="D3"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2]})
        for targets in ({"person": [self.p1]}, {"person": [self.p1, self.p2]}, {"person": [self.p2, self.p1]}):
            sv.save(rec(number="D3"), rid, [], [], "correspondence", targets=targets)
        g = dist.electronic_page({"status": "all"})["groups"][0]
        active = [(r["target_type"], r["target_id"]) for r in g["rows"] if r["state"] != dist_rules.CANCELLED]
        self.assertEqual(len(active), len(set(active)))
        self.assertEqual(g["stats"]["total"], 2)


class TestPermissionsAndScope(Base8):
    def setUp(self):
        super().setUp()
        self.rid = sv.save(rec(number="P1"), None, ATT, [], "correspondence",
                           targets={"person": [self.p1, self.p2], "position": [self.pos], "branch": [self.b2]})

    def seen(self, user):
        self.as_user(user)
        return {(r["target_type"], r["target_id"]) for g in dist.electronic_page()["groups"] for r in g["rows"]}

    def test_visibility_by_person_branch_and_additional_work(self):
        self.assertEqual(self.seen("admin"), {("person", self.p1), ("person", self.p2), ("position", self.pos), ("branch", self.b2)})
        self.assertEqual(self.seen("u_p1"), {("person", self.p1)})
        self.assertEqual(self.seen("u_p2"), {("person", self.p2)})
        self.assertEqual(self.seen("u_p3"), {("position", self.pos)})                    # كمال يرى عمله الإضافي لا فرعه ولا الأفراد
        self.assertEqual(self.seen("u_b2"), {("branch", self.b2)})
        self.assertEqual(self.seen("editor1"), set())
        self.assertEqual(self.seen("viewer1"), set())

    def test_timeline_and_confirm_are_denied_outside_scope(self):
        self.as_user("u_p1")
        with self.assertRaises(PermissionDenied):
            dist.target_timeline("correspondence", self.rid, "person", self.p2)
        with self.assertRaises(PermissionDenied):
            dist.confirm_distribution("correspondence", self.rid, "person", self.p2)        # لا يؤكد نيابة عن غيره

    def test_viewer_cannot_modify_or_export(self):
        self.as_user("viewer1")
        with self.assertRaises(PermissionDenied):
            sv.save(rec(number="X"), None, ATT, [], "correspondence")
        with self.assertRaises(PermissionDenied):
            sv.lookup_add("person", "ممنوع", in_both=True)
        with self.assertRaises(PermissionDenied):
            dist.export_follow_up("all")
        with self.assertRaises(PermissionDenied):
            vo.set_members(1, [])

    def test_editor_edits_and_exports_but_cannot_administer(self):
        self.as_user("editor1")
        self.assertTrue(sv.save(rec(number="E1"), None, ATT, [], "correspondence"))
        from app import crew_report
        self.assertTrue(crew_report.export_word(crew_report.collect("totals")).exists())
        with self.assertRaises(PermissionDenied):
            sv.create_user("hack", "x", PW, "admin")

    def test_actual_person_and_account_recorded_on_confirmation(self):
        self.as_user("u_p1")
        self.open_att("correspondence", self.rid)
        dist.confirm_distribution("correspondence", self.rid, "person", self.p1)
        self.as_user("admin")
        row = next(r for g in dist.electronic_page()["groups"] for r in g["rows"] if r["target_id"] == self.p1 and r["target_type"] == "person")
        self.assertEqual((row["state"], row["confirmed_account"], row["confirmed_by"]), ("confirmed", "u_p1", "رائد / أحمد"))
        self.assertIsNotNone(row["confirmed_at"])
        with Session() as s:
            ev = s.scalars(select(DistributionEvent).where(DistributionEvent.event == "confirmed")).one()
            self.assertEqual((ev.username, ev.actor_name), ("u_p1", "رائد / أحمد"))

    def test_confirm_requires_opening_and_cannot_repeat(self):
        self.as_user("u_p1")
        with self.assertRaises(AppError):
            dist.confirm_distribution("correspondence", self.rid, "person", self.p1)        # لم يفتح المرفق
        self.open_att("correspondence", self.rid)
        dist.confirm_distribution("correspondence", self.rid, "person", self.p1)
        with self.assertRaises(AppError):
            dist.confirm_distribution("correspondence", self.rid, "person", self.p1)


class TestWholeApplication(Base8):
    def seed(self):
        with Session() as s, s.begin():
            c = VoyageCategory(name="تدريب"); s.add(c); s.flush(); cat = c.id
        now = clock.now().replace(second=0, microsecond=0)
        vid = vo.save_voyage({"name": "طلعة", "category_id": cat, "topic": "م", "start_at": now - timedelta(days=4),
                              "end_at": now - timedelta(days=4) + timedelta(hours=5), "sea_hours": "5", "nautical_miles": "20",
                              "member_ids": [self.p1, self.p3]})
        d = clock.now().date()
        vs.save_visit({"company_id": sv.lookup_add("company", "شركة"), "subject": "زيارة", "start_date": d - timedelta(days=3),
                       "end_date": d - timedelta(days=3), "is_general": True}, None, {})
        sv.save(rec(number="A1", response_required=True, response_immediate=True, received_at=clock.now() - timedelta(hours=70)),
                None, ATT, [], "correspondence", targets={"person": [self.p1]}, tasks={"response": {"branch": [self.b1]}})
        sv.save(rec("صادر", "S1"), None, ATT, [], "signal", targets={"branch": [self.b2]})
        return vid

    def test_every_page_opens_and_refreshes_for_every_role(self):
        from app import ui
        self.seed()
        for user in ("admin", "editor1", "viewer1", "u_p1", "u_p3", "u_b2"):
            self.as_user(user)
            with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
                win = ui.MainWindow()
            for i, (name, page) in enumerate(win.pages):
                win.sidebar.setCurrentRow(i)
                if hasattr(page, "refresh"):
                    page.refresh()
            win.refresh_all()
            win.deleteLater()

    def test_data_untouched_by_reading_pages(self):
        self.seed()
        with Session() as s:
            before = (s.scalar(text("select count(*) from correspondence")), s.scalar(text("select count(*) from record_targets")),
                      s.scalar(text("select count(*) from distribution_events")))
        dist.electronic_page(); dist.pending_followup(clock.now() + timedelta(days=9)); vo.person_statistics(); vs.list_visits()
        with Session() as s:
            after = (s.scalar(text("select count(*) from correspondence")), s.scalar(text("select count(*) from record_targets")),
                     s.scalar(text("select count(*) from distribution_events")))
        self.assertEqual(before, after)

    def test_performance_on_larger_data(self):
        for i in range(60):
            sv.save(rec(number=f"L{i}"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2, self.p3]})
        t = time.perf_counter(); data = dist.electronic_page(); first = time.perf_counter() - t
        self.assertEqual(data["summary"]["total"], 180)
        t = time.perf_counter(); dist.pending_followup(clock.now() + timedelta(days=5)); second = time.perf_counter() - t
        self.assertLess(first, 4.0)
        self.assertLess(second, 4.0)


if __name__ == "__main__":
    unittest.main()
