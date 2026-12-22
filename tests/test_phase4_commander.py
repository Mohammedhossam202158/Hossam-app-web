"""المرحلة 4: دور «القائد» (حساب واحد) والاطلاع التلقائي عند فتح التفاصيل، وإزالة أزرار Seen by CO."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from tests.test_final3_view_scope import ATT, PW, Base3, rec
    from app import services as sv
    from app.security import AppError, PermissionDenied
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


class TestPhase4Static(unittest.TestCase):
    def test_seen_buttons_removed_and_auto_view_wired(self):
        ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('make_button("✔ Seen by CO"', ui)
        self.assertNotIn("def toggle_seen", ui)
        self.assertNotIn("def mark_seen", ui)
        self.assertIn("sv.record_commander_view(self.cid, self.kind)", ui)
        self.assertIn("def showEvent", ui[ui.index("class CorrespondenceDialog"):])


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestCommander(Base3):
    def uid(self, username):
        self.login("admin")
        return next(u.id for u in sv.list_users() if u.username == username)

    def roles(self):
        self.login("admin")
        return {u.username: (u.role, u.is_commander) for u in sv.list_users()}

    def test_only_one_commander_roles_unchanged_admin_only(self):
        before = {k: v[0] for k, v in self.roles().items()}
        sv.set_commander(self.uid("editor1"))
        sv.set_commander(self.uid("viewer1"))
        after = self.roles()
        self.assertEqual([k for k, v in after.items() if v[1]], ["viewer1"])               # حساب واحد فقط
        self.assertEqual({k: v[0] for k, v in after.items()}, before)                      # لا تغيير في الأدوار
        self.login("editor1")
        with self.assertRaises(PermissionDenied):
            sv.set_commander(None)
        self.login("admin")
        sv.set_commander(None)
        self.assertEqual([k for k, v in self.roles().items() if v[1]], [])

    def test_inactive_account_cannot_be_commander(self):
        uid = self.uid("viewer1")
        sv.set_user_active(uid, False)
        with self.assertRaises(AppError):
            sv.set_commander(uid)

    def test_auto_seen_only_for_commander(self):
        rid = sv.save(rec("وارد", number="C-1", title="للقائد"), None, ATT, [], "correspondence")
        sv.set_commander(self.uid("editor1"))
        for other in ("admin", "viewer1", "u_p1"):                                        # المدير العادي وغيره: لا اطلاع تلقائي
            self.login(other)
            self.assertFalse(sv.record_commander_view(rid, "correspondence"), other)
        self.assertFalse(sv.get(rid, "correspondence").seen_by_co)
        self.login("editor1")
        self.assertTrue(sv.record_commander_view(rid, "correspondence"))
        obj = sv.get(rid, "correspondence")
        self.assertTrue(obj.seen_by_co)
        self.assertEqual(obj.seen_by, "editor1")
        self.assertIsNotNone(obj.seen_at)
        first = obj.seen_at
        self.assertFalse(sv.record_commander_view(rid, "correspondence"))                  # مرة واحدة، والسجل القديم لا يتغيّر
        self.assertEqual(sv.get(rid, "correspondence").seen_at, first)

    def test_dialog_records_only_when_really_shown_and_has_no_seen_button(self):
        from app.ui import CorrespondenceDialog
        rid = sv.save(rec("وارد", number="C-2", title="نافذة"), None, ATT, [], "correspondence")
        sv.set_commander(self.uid("editor1"))
        self.login("editor1")
        dlg = CorrespondenceDialog(None, rid)
        self.assertFalse(hasattr(dlg, "btn_seen"))
        self.assertFalse(sv.get(rid, "correspondence").seen_by_co)                         # أُنشئت ولم تُعرض بعد
        dlg.show()
        self.assertTrue(sv.get(rid, "correspondence").seen_by_co)
        self.assertIn("Seen by CO", dlg.seen_label.text())
        dlg.close()
        self.login("admin")                                                                # مدير غير قائد
        other = sv.save(rec("وارد", number="C-3", title="مدير"), None, ATT, [], "correspondence")
        dlg2 = CorrespondenceDialog(None, other); dlg2.show()
        self.assertFalse(sv.get(other, "correspondence").seen_by_co)


if __name__ == "__main__":
    unittest.main()
