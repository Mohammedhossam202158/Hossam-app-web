"""المرحلة 8: ملخص تأكيد الاطلاع للتوزيعة الإلكترونية لسجل (distribution.record_review) وفصله عن حالة الرد وفتح المرفق.
تحتاج: pip install -r requirements.txt   التشغيل:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scopehelper  # noqa: E402

from sqlalchemy import select, text  # noqa: E402

from app import clock, distribution as dist, security, services as sv, status_style as ss  # noqa: E402
from app.database import Base, Session  # noqa: E402
from app.security import PermissionDenied  # noqa: E402

ATT = [{"name": "كتاب", "link": "https://example.com/a.pdf", "description": ""}]
PW = "secret123"


def rec(ctype="وارد", number="1", **kw):
    d = {"type": ctype, "number": number, "code": "", "date": clock.now().date(), "title": "عنوان " + number, "subject": "",
         "department_id": None, "origin_entity_id": None, "recipient_entity_id": None, "receiving_entity_id": None,
         "is_copy": False, "received_at": clock.now() if ctype == "وارد" else None, "status": "جديدة", "importance": "عادية",
         "confidentiality": "عادية", "employee": "", "notes": ""}
    d.update(kw)
    return d


def add_paper_target(kind, record_id, target_type, target_id):
    """صف توزيعة قديم (ورقي) كما كان قبل التوزيع الإلكتروني التلقائي."""
    from app.database import RecordTarget
    with Session() as s, s.begin():
        s.add(RecordTarget(kind=kind, record_id=record_id, target_type=target_type, target_id=target_id, electronic=False))


class TestRecordReview(unittest.TestCase):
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
        self.p1, self.p2 = sv.lookup_add("person", "أحمد", in_both=True), sv.lookup_add("person", "بلال", in_both=True)
        sv.create_user("u_p1", "حساب أحمد", PW, "viewer", person_id=self.p1)
        sv.create_user("u_p2", "حساب بلال", PW, "viewer", person_id=self.p2)
        sv.create_user("watcher", "مشاهد", PW, "viewer")
        self.rid = sv.save(rec(number="R1"), None, ATT, [], "correspondence", targets={"person": [self.p1, self.p2], "electronic": True})

    def as_user(self, username: str):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if username == "admin":                              # المدير كان يرى الكل؛ الآن بالاختيار «عرض جميع البيانات» (الافتراضي: ما يخصه فقط)
            from app import viewscope
            viewscope.set_mode("all")

    def act(self, username: str, confirm: bool):
        self.as_user(username)
        att_id = dist.record_attachments("correspondence", self.rid)[0]["id"]
        with mock.patch.object(sv.webbrowser, "open", return_value=True):
            dist.open_distribution_attachment("correspondence", self.rid, att_id)
        if confirm:
            dist.confirm_distribution("correspondence", self.rid, "person", {"u_p1": self.p1, "u_p2": self.p2}[username])

    def review(self):
        self.as_user("admin")
        return dist.record_review("correspondence", self.rid)

    def test_progress_red_until_everyone_confirms_and_open_is_not_confirm(self):
        r = self.review()
        self.assertEqual((r["confirmed"], r["total"]), (0, 2))
        self.assertEqual(ss.review_summary(r["confirmed"], r["total"]), ("⏳ لم يُؤكَّد الاطلاع (0/2)", ss.RED))
        self.act("u_p1", confirm=False)                                                         # فتح المرفق فقط
        r = self.review()
        states = {t["name"]: t["state"] for t in r["targets"]}
        self.assertEqual(states, {"أحمد": "opened", "بلال": "new"})
        self.assertEqual(r["confirmed"], 0)                                                    # لا يُحسب تأكيدًا
        self.assertEqual(ss.review_color(states["أحمد"]), ss.RED)
        self.act("u_p1", confirm=True)
        r = self.review()
        self.assertEqual(ss.review_summary(r["confirmed"], r["total"]), ("⏳ تأكيد الاطلاع جزئي (1/2)", ss.RED))
        self.act("u_p2", confirm=True)
        r = self.review()
        self.assertEqual(ss.review_summary(r["confirmed"], r["total"]), ("✔ تم تأكيد الاطلاع (2/2)", ss.GREEN))
        self.assertEqual({t["confirmed_by"] for t in r["targets"]}, {"أحمد", "بلال"})

    def test_paper_distribution_has_no_review_and_response_state_is_independent(self):
        self.as_user("admin")
        paper = sv.save(rec(number="PAPER"), None, ATT, [], "correspondence")
        add_paper_target("correspondence", paper, "person", self.p1)                           # توزيعة قديمة ورقية
        self.as_user("admin")
        r = dist.record_review("correspondence", paper)
        self.assertEqual((r["confirmed"], r["total"], r["targets"]), (0, 0, []))
        self.assertEqual(ss.review_summary(0, 0)[0], "")
    def test_permissions_and_scope(self):
        self.as_user("u_p1")                                                                    # مشاهد مرتبط بأحمد: يرى هدفه فقط
        mine = dist.record_review("correspondence", self.rid)
        self.assertEqual([t["name"] for t in mine["targets"]], ["أحمد"])
        self.assertEqual((mine["confirmed"], mine["total"]), (0, 1))
        self.as_user("watcher")                                                                 # غير مرتبط: لا شيء
        self.assertEqual(dist.record_review("correspondence", self.rid)["total"], 0)
        self.as_user("admin")
        self.assertEqual(dist.record_review("correspondence", self.rid)["total"], 2)           # المدير يرى الكل


if __name__ == "__main__":
    unittest.main()
