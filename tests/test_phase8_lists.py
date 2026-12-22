"""المرحلة 8: إدارة القوائم — الحذف الآمن، تسمية «القيادة/الأفرع»، الترتيب اليدوي للأفرع والأعمال الإضافية، وترتيب الأقسام والأشخاص حسب الفرع."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from tests.test_final3_view_scope import ATT, Base3, rec
    from app import services as sv
    from app.security import AppError, PermissionDenied
    HAVE = True
except Exception:                                   # pragma: no cover
    HAVE, Base3 = False, unittest.TestCase


def src(name: str) -> str:
    return (ROOT / "app" / name).read_text(encoding="utf-8")


class TestPhase8Static(unittest.TestCase):
    def test_schema_and_rename(self):
        self.assertIn('"branch": (Branch, "القيادة/الأفرع")', src("services.py"))
        mig = src("migrations.py")
        self.assertIn("ALTER TABLE branches ADD COLUMN sort_order", mig)
        self.assertIn("ALTER TABLE positions ADD COLUMN sort_order", mig)
        db = src("database.py")
        self.assertEqual(db.count("sort_order: Mapped[int]"), 2)

    def test_delete_is_permission_guarded_and_usage_checked(self):
        body = src("services.py")
        body = body[body.index("def lookup_delete"):body.index("def _short_text")]
        self.assertIn('require("delete")', body)
        self.assertLess(body.index("lookup_usage(kind, item_id)"), body.index("s.delete(obj)"))

    def test_ui_buttons_and_no_alphabetical_override(self):
        ui = src("ui.py")
        for needle in ('"🗑 حذف"', "sv.lookup_move(self.kind, item.id, direction)", 'LookupPanel("branch", "القيادة/الأفرع")'):
            self.assertIn(needle, ui, needle)
        pick = ui[ui.index("    def pick(self) -> None:\n        self.reload()"):ui.index("class AddAttachmentsDialog")]
        self.assertNotIn("sorted(self._objs.values()", pick)                    # لا ترتيب أبجدي يلغي الترتيب اليدوي


@unittest.skipUnless(HAVE, "يحتاج SQLAlchemy وPySide6")
class TestListsOrderAndDelete(Base3):
    def setUp(self):
        super().setUp()
        self.login("admin")

    def names(self, kind):
        return [o.name for o in sv.lookup_list(kind, False)]

    def test_manual_order_for_branches_and_positions(self):
        a, b, c = (sv.lookup_add("branch", n) for n in ("فرع أ", "فرع ب", "فرع ج"))
        self.assertEqual([n for n in self.names("branch") if n.startswith("فرع ")], ["فرع أ", "فرع ب", "فرع ج"])      # أبجدي حتى يُحدَّد الترتيب
        sv.lookup_set_order("branch", [c, a, b])
        self.assertEqual([n for n in self.names("branch") if n.startswith("فرع ")], ["فرع ج", "فرع أ", "فرع ب"])
        sv.lookup_move("branch", b, -1)
        self.assertEqual([n for n in self.names("branch") if n.startswith("فرع ")], ["فرع ج", "فرع ب", "فرع أ"])
        p1, p2 = sv.lookup_add("position", "عمل 1"), sv.lookup_add("position", "عمل 2")
        sv.lookup_move("position", p2, -1)
        self.assertEqual([n for n in self.names("position") if n.startswith("عمل ")], ["عمل 2", "عمل 1"])
        self.assertEqual(p1 != p2, True)

    def test_departments_and_people_follow_branch_order(self):
        a, b = sv.lookup_add("branch", "فرع أ"), sv.lookup_add("branch", "فرع ب")
        da, db_ = sv.lookup_add("department", "قسم أ", a), sv.lookup_add("department", "قسم ب", b)
        pa, pb = sv.lookup_add("person", "سامي", a), sv.lookup_add("person", "حسام", b)
        sv.lookup_set_order("branch", [b, a])
        deps = [o.name for o in sv.lookup_list("department", False) if o.name in ("قسم أ", "قسم ب")]
        self.assertEqual(deps, ["قسم ب", "قسم أ"])
        ppl = [o.name for o in sv.lookup_list("person", False) if o.name in ("سامي", "حسام")]
        self.assertEqual(ppl, ["حسام", "سامي"])                                                           # فرع ب أولًا ثم أ
        self.assertTrue(da and db_ and pa and pb)

    def test_safe_delete(self):
        free = sv.lookup_add("branch", "فرع حر")
        used = sv.lookup_add("branch", "فرع مستخدم")
        sv.lookup_add("person", "فلان", used)
        with self.assertRaises(AppError) as ctx:
            sv.lookup_delete("branch", used)
        self.assertIn("تعطيل", str(ctx.exception))
        self.assertIn(used, [o.id for o in sv.lookup_list("branch", False)])                              # لم يُحذف
        sv.set_fixed_targets({"branch": [free], "position": [], "person": []})
        sv.lookup_delete("branch", free)
        self.assertNotIn(free, [o.id for o in sv.lookup_list("branch", False)])
        self.assertEqual(sv.get_fixed_targets(active_only=False)["branch"], [])                             # أُزيل من الثوابت أيضًا

    def test_delete_blocked_when_used_by_record_target_and_for_non_admin(self):
        b = sv.lookup_add("branch", "فرع توزيع")
        sv.save(rec(number="DEL-1"), None, ATT, [], "correspondence", targets={"branch": [b]})
        with self.assertRaises(AppError):
            sv.lookup_delete("branch", b)
        spare = sv.lookup_add("branch", "فرع زائد")
        self.login("editor1")                                                                              # المحرر يدير القوائم لكن لا يحذف
        with self.assertRaises(PermissionDenied):
            sv.lookup_delete("branch", spare)

    def test_multiselect_dialog_group_headers_are_not_selectable(self):
        from app.ui import MultiSelectDialog
        dlg = MultiSelectDialog(None, "اختبار", [(1, "أحمد"), (2, "سامي"), (3, "حسام")], {2}, groups={1: "فرع أ", 2: "فرع أ", 3: "فرع ب"})
        self.assertEqual(dlg.list.count(), 5)                                                              # عنوانان + ثلاثة
        dlg.choose()
        self.assertEqual(dlg.selected_ids, [2])


if __name__ == "__main__":
    unittest.main()
