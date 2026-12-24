"""المرحلة 1 (الخطة الجديدة): دخول كل مستلم جديد التوزيع الإلكتروني تلقائيًا، منع التكرار، سجل التعديلات، مهلة كل مستلم، والعمل الإضافي
في العرض والرد (حفظ وبحث وتصفية ومتابعة). تحتاج: pip install -r requirements.txt   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scopehelper  # noqa: E402

from sqlalchemy import select, text  # noqa: E402

from app import clock, distribution as dist, reports, security, services as sv  # noqa: E402
from app.database import Base, DistributionEvent, RecordTarget, RecordTargetLog, Session  # noqa: E402
from app.security import AppError  # noqa: E402

ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]
PW = "secret123"


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


class TestAutomaticDistribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        scopehelper.see_all(self)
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
        self.b1 = sv.lookup_add("branch", "فرع 1")
        self.p1, self.p2 = sv.lookup_add("person", "أحمد", self.b1, in_both=True), sv.lookup_add("person", "بلال", self.b1, in_both=True)
        self.pos = sv.lookup_add("position", "رئيس لجنة")
        sv.set_position_holders(self.pos, [self.p1])
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        self.rid = sv.save(rec(number="R1"), None, ATT, [], "correspondence", targets={"branch": [self.b1]})

    def as_user(self, username: str):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)

    def rows(self, rid=None):
        with Session() as s:
            return {(r.target_type, r.target_id): r for r in s.scalars(select(RecordTarget).where(RecordTarget.record_id == (rid or self.rid)))}

    def logs(self, rid=None):
        with Session() as s:
            return [(r.action, r.target_type, r.target_id, r.token) for r in
                    s.scalars(select(RecordTargetLog).where(RecordTargetLog.record_id == (rid or self.rid)).order_by(RecordTargetLog.id))]

    def edit(self, targets, rid=None):
        self.as_user("admin")
        sv.save(rec(number="R1"), rid or self.rid, [], [], "correspondence", targets=targets)

    # ---- الدخول التلقائي ومنع التكرار
    def test_every_recipient_is_electronic_without_any_choice(self):
        row = self.rows()[("branch", self.b1)]
        self.assertTrue(row.electronic and row.dist_token and row.electronic_at and row.electronic_by == "admin")
        self.assertEqual(self.logs(), [("added", "branch", self.b1, row.dist_token)])

    def test_edit_adds_only_new_recipients_and_never_duplicates_or_restarts_existing(self):
        before = self.rows()[("branch", self.b1)]
        token, at = before.dist_token, before.electronic_at
        time.sleep(0.01)
        self.edit({"branch": [self.b1], "person": [self.p1], "position": [self.pos]})
        self.edit({"branch": [self.b1], "person": [self.p1], "position": [self.pos]})            # حفظ ثانٍ بلا تغيير
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r.electronic for r in rows.values()))
        self.assertEqual((rows[("branch", self.b1)].dist_token, rows[("branch", self.b1)].electronic_at), (token, at))   # مهلته لم تُعَد
        self.assertGreater(rows[("person", self.p1)].electronic_at, at)                           # مهلة المستلم الجديد من لحظة دخوله
        self.assertEqual([a for a, *_ in self.logs()].count("added"), 3)                          # لا سجل مكرر للمستلمين القائمين

    def test_each_recipients_deadline_is_independent_and_starts_at_entry(self):
        self.edit({"branch": [self.b1], "person": [self.p1]})
        rows = self.rows()
        first, second = rows[("branch", self.b1)].electronic_at, rows[("person", self.p1)].electronic_at
        later = max(first, second) + timedelta(hours=3)
        self.as_user("admin")
        data = {(r["target_type"]): r for r in dist.follow_up("pending", later)["rows"]}
        self.assertEqual(set(data), {"branch", "person"})                                        # كلاهما يحتاج تأكيدًا فورًا (لا مهلة)
        self.assertIsNone(data["branch"]["due_at"]); self.assertIsNone(data["person"]["due_at"])
        self.assertEqual(data["branch"]["waiting_for"], later - first)                           # الانتظار يُحسب من دخول المستلم نفسه
        self.assertEqual(data["person"]["waiting_for"], later - second)

    # ---- الحذف والتغيير يحفظان التاريخ
    def test_removing_a_recipient_keeps_history_events_and_confirmation(self):
        self.edit({"branch": [self.b1], "person": [self.p1]})
        self.as_user("u_p1")
        att_id = dist.record_attachments("correspondence", self.rid)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment("correspondence", self.rid, att_id)
        dist.confirm_distribution("correspondence", self.rid, "person", self.p1)
        token = self.rows()[("person", self.p1)].dist_token
        self.edit({"branch": [self.b1]})                                                          # حذف المستلم من التوزيعة
        self.assertNotIn(("person", self.p1), self.rows())
        with Session() as s:
            kinds = [e.event for e in s.scalars(select(DistributionEvent).where(DistributionEvent.token == token).order_by(DistributionEvent.id))]
        self.assertEqual(kinds, ["opened", "confirmed"])                                          # الفتح والتأكيد باقيان
        self.assertIn(("removed", "person", self.p1, token), self.logs())                         # والحذف مسجَّل بتاريخه
        self.edit({"branch": [self.b1], "person": [self.p1]})                                     # إعادته: توزيعة جديدة برمز ومهلة جديدين
        new = self.rows()[("person", self.p1)]
        self.assertNotEqual(new.dist_token, token)
        self.as_user("admin")
        status = {r["target_type"]: r["state"] for r in dist.follow_up("all")["rows"]}
        self.assertEqual(status["person"], "new")                                                 # يحتاج تأكيدًا جديدًا
        self.assertEqual(sum(1 for a, t, i, _ in self.logs() if (t, i) == ("person", self.p1)), 3)   # إضافة، حذف، إضافة

    def test_log_cannot_be_modified_or_deleted(self):
        with self.assertRaises(AppError):
            with Session() as s, s.begin():
                s.scalars(select(RecordTargetLog)).first().by_user = "مزوَّر"
        with self.assertRaises(AppError):
            with Session() as s, s.begin():
                s.delete(s.scalars(select(RecordTargetLog)).first())
        with self.assertRaises(Exception):
            with Session() as s, s.begin():
                s.execute(text("UPDATE record_target_log SET by_user = 'مزوَّر'"))

    def test_old_paper_rows_are_left_alone_and_record_without_attachment_cannot_be_distributed(self):
        self.as_user("admin")
        old = sv.save(rec(number="OLD"), None, ATT, [], "correspondence")
        with Session() as s, s.begin():
            s.add(RecordTarget(kind="correspondence", record_id=old, target_type="branch", target_id=self.b1, electronic=False))
        self.edit({"branch": [self.b1], "person": [self.p2]}, rid=old)
        flags = {k: r.electronic for k, r in self.rows(old).items()}
        self.assertEqual(flags, {("branch", self.b1): False, ("person", self.p2): True})
        atts = [a.id for a in sv.list_attachments(old)]
        sv.save(rec(number="OLD"), old, [], atts, "correspondence")
        with self.assertRaises(AppError):
            sv.save(rec(number="OLD"), old, [], [], "correspondence", targets={"branch": [self.b1], "person": [self.p2], "position": [self.pos]})


class TestAdditionalWorksInTasks(TestAutomaticDistribution):
    def setUp(self):
        super().setUp()
        scopehelper.see_all(self)

    def make(self, number="T1"):
        self.as_user("admin")
        return sv.save(rec(number=number, response_required=True), None, ATT, [], "correspondence", tasks={
            "present": {"branch": [], "department": [], "person": [], "position": [self.pos]},
            "response": {"branch": [], "department": [], "person": [], "position": [self.pos]}})

    def test_saved_displayed_and_editable(self):
        rid = self.make()
        for purpose in ("present", "response"):
            sel = sv.get_task_selection(rid, "correspondence", purpose)
            self.assertEqual([t[0] for t in sel["position"]], [self.pos], purpose)
            rows = sv.list_presentations(rid, "correspondence", purpose)
            self.assertEqual([(t["target_type"], t["target_label"]) for t in rows if t["target_type"] == "position"], [("position", "العمل الإضافي")])
        sv.assign_presentation(rid, "position", [sv.lookup_add("position", "أمين اللجنة")], "correspondence", "present")
        self.assertEqual(len(sv.get_task_selection(rid, "correspondence", "present")["position"]), 2)

    def test_search_filter_follow_up_and_export_by_additional_work(self):
        rid = self.make("T2")
        other = sv.save(rec(number="T3"), None, ATT, [], "correspondence")
        self.assertEqual({r.id for r in reports.search_records(reports.Filters(position_id=self.pos), "correspondence").rows}, {rid})
        self.assertEqual({r.id for r in reports.search_records(reports.Filters(), "correspondence").rows}, {rid, other, self.rid})
        items, _ = reports.follow_up(reports.Filters(position_id=self.pos))
        self.assertEqual({(i["record_id"], i["target_type"]) for i in items}, {(rid, "position")})
        self.assertTrue(all(i["target"] for i in items))
        import openpyxl
        cells = {str(c.value) for ws in openpyxl.load_workbook(reports.export_records(reports.Filters(position_id=self.pos), "correspondence"))
                 for row in ws.iter_rows() for c in row if c.value}
        self.assertTrue(any("رئيس لجنة" in v for v in cells))

    def test_distribution_by_additional_work_also_matches_the_filter(self):
        self.edit({"branch": [self.b1], "position": [self.pos]})
        self.assertIn(self.rid, {r.id for r in reports.search_records(reports.Filters(position_id=self.pos), "correspondence").rows})


if __name__ == "__main__":
    unittest.main()
