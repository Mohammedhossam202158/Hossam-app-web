"""المرحلة 2 (التطوير الإضافي): الترحيل 24 (persons.pool)، فصل «طاقم السفينة» عن «طاقم السفينة أثناء طلعات الإبحار»، الأعمال الإضافية
المتعددة للشخص على جدول position_persons نفسه، وتنسيق «رتبة / اسم».
- الاختبارات الثابتة وترحيل sqlite تعمل بلا مكتبات.  - اختبارات الخدمات تحتاج SQLAlchemy.  - اختبارات الواجهة تحتاج PySide6 (offscreen)."""
import ast
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="corr_test_")
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(TMP) / "data"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import migrations, textutil  # noqa: E402


def source_of(file: str, name: str) -> str:
    text = (ROOT / "app" / file).read_text(encoding="utf-8")
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return ast.get_source_segment(text, node)


class TestMigration24(unittest.TestCase):
    def legacy(self, members: list[int]) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE persons (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE voyage_members (id INTEGER PRIMARY KEY, voyage_id INT, person_id INT)")
        conn.executemany("INSERT INTO persons (id, name) VALUES (?, ?)", [(i, f"فرد {i}") for i in range(1, 6)])
        conn.executemany("INSERT INTO voyage_members (voyage_id, person_id) VALUES (1, ?)", [(m,) for m in members])
        return conn

    def run_step(self, conn):
        for statement in migrations.STEPS[24]:
            conn.execute(statement)

    def test_latest_is_24_and_step_exists(self):
        self.assertEqual(migrations.LATEST, 25)
        self.assertIn(24, migrations.STEPS)

    def test_everyone_main_when_no_voyage_members(self):
        conn = self.legacy([])
        self.run_step(conn)
        self.assertEqual(conn.execute("SELECT DISTINCT pool FROM persons").fetchall(), [("main",)])

    def test_existing_voyage_members_become_both_and_others_stay_main(self):
        conn = self.legacy([2, 2, 4])
        self.run_step(conn)
        self.assertEqual(dict(conn.execute("SELECT id, pool FROM persons").fetchall()), {1: "main", 2: "both", 3: "main", 4: "both", 5: "main"})

    def test_step_never_touches_other_columns_or_row_counts(self):
        conn = self.legacy([1])
        before = conn.execute("SELECT id, name FROM persons ORDER BY id").fetchall()
        self.run_step(conn)
        self.assertEqual(conn.execute("SELECT id, name FROM persons ORDER BY id").fetchall(), before)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM voyage_members").fetchone()[0], 1)


class TestLabelAndStatic(unittest.TestCase):
    def test_rank_slash_name_and_separate_fields(self):
        self.assertEqual(textutil.person_label("رائد", "محمد أحمد"), "رائد / محمد أحمد")
        self.assertEqual(textutil.person_label("", "محمد أحمد"), "محمد أحمد")
        self.assertEqual(textutil.person_label(" نقيب ", " بلال "), "نقيب / بلال")
        self.assertEqual(textutil.person_label("رائد", ""), "رائد")

    def test_single_source_for_label(self):
        self.assertIn("textutil.person_label(", source_of("database.py", "Person"))
        self.assertIn("textutil.person_label(", (ROOT / "app" / "crew_stats.py").read_text(encoding="utf-8"))

    def test_services_define_separate_lists_over_the_same_table(self):
        text = (ROOT / "app" / "services.py").read_text(encoding="utf-8")
        self.assertIn('"voyage_crew": (Person,', text)
        self.assertIn('POOLS_OF = {"person": ("main", "both"), "voyage_crew": ("voyage", "both")}', text)
        self.assertNotIn("class VoyageCrew", (ROOT / "app" / "database.py").read_text(encoding="utf-8"))     # لا جدول موازٍ

    def test_voyage_services_check_pool_for_new_members_only(self):
        self.assertIn("_check_voyage_pool(p)", source_of("voyages.py", "add_member"))
        src = source_of("voyages.py", "set_members")
        self.assertIn("_check_voyage_pool(persons[i])", src)
        self.assertLess(src.index("for i in add:"), src.index("_check_voyage_pool"))                  # الفحص على الجدد (add) فقط

    def test_ui_wiring(self):
        ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        self.assertIn('LookupPanel("voyage_crew", "طاقم السفينة أثناء طلعات الإبحار")', ui)
        self.assertIn('MultiSelect("position", "الأعمال الإضافية")', source_of("ui.py", "LookupEditDialog"))
        self.assertIn('"voyage_crew"', source_of("ui_voyages.py", "VoyageMembersDialog"))


try:
    from sqlalchemy import select
    from app import security, services as sv, voyages as vo
    from app.database import Base, PositionPerson, Session
    from app.security import AppError, CurrentUser, PermissionDenied
    HAVE_DB = True
except Exception:                                              # pragma: no cover
    HAVE_DB = False


def login(role="admin"):
    security.login(CurrentUser(1, role, role, role))


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestSeparatedLists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        self.main = sv.lookup_add("person", "أحمد", rank="رائد")
        self.voy = sv.lookup_add("voyage_crew", "بلال", rank="نقيب")
        self.both = sv.lookup_add("person", "جمال", rank="رقيب", in_both=True)
        self.cat = sv.lookup_add("voyage_category", "تدريب")
        self.vid = vo.save_voyage({"name": "ط1", "category_id": self.cat, "topic": "ت", "start_at": datetime(2026, 6, 10, 8, 0),
                                   "end_at": datetime(2026, 6, 10, 16, 0)})

    def names(self, kind, **kw):
        return sorted(p.name for p in sv.lookup_list(kind, **kw))

    def test_lists_are_separate_and_distribution_picker_never_shows_voyage_only(self):
        self.assertEqual(self.names("person"), ["أحمد", "جمال"])
        self.assertEqual(self.names("voyage_crew"), ["بلال", "جمال"])
        self.assertEqual(self.names("person", pool="all"), ["أحمد", "بلال", "جمال"])

    def test_labels_put_rank_first(self):
        self.assertEqual({p.name: p.label for p in sv.lookup_list("person", pool="all")}["أحمد"], "رائد / أحمد")

    def test_duplicate_name_across_lists_gives_a_helpful_message(self):
        with self.assertRaises(AppError) as cm:
            sv.lookup_add("voyage_crew", "أحمد")
        self.assertIn("موجود في قائمة", str(cm.exception))
        with self.assertRaises(AppError):
            sv.lookup_add("person", "جمال")                    # موجود في القائمتين: رسالة التكرار العادية

    def test_in_both_toggle_moves_person_between_lists_without_losing_data(self):
        sv.lookup_update("person", self.main, "أحمد", in_both=True)
        self.assertIn("أحمد", self.names("voyage_crew"))
        sv.lookup_update("voyage_crew", self.main, "أحمد", in_both=False)       # من قائمة الطلعات: يصبح للطلعات فقط
        self.assertNotIn("أحمد", self.names("person"))
        self.assertIn("أحمد", self.names("voyage_crew"))
        self.assertEqual(self.names("person", pool="all"), ["أحمد", "بلال", "جمال"])

    def test_cannot_edit_person_through_the_wrong_list(self):
        with self.assertRaises(AppError):
            sv.lookup_update("voyage_crew", self.main, "أحمد")

    def test_voyage_members_only_from_voyage_list_but_existing_members_stay(self):
        with self.assertRaises(AppError):
            vo.add_member(self.vid, self.main)
        with self.assertRaises(AppError):
            vo.set_members(self.vid, [self.main])
        vo.set_members(self.vid, [self.voy, self.both])
        sv.lookup_update("person", self.both, "جمال", in_both=False)             # خرج من قائمة الطلعات
        self.assertEqual(vo.set_members(self.vid, [self.voy, self.both]), {"added": 0, "removed": 0})
        self.assertEqual(sorted(m["person_id"] for m in vo.get_members(self.vid)), sorted([self.voy, self.both]))

    def test_positions_are_two_way_on_the_same_table_with_history(self):
        p1, p2 = sv.lookup_add("position", "المتابعة"), sv.lookup_add("position", "التدريب")
        pid = sv.lookup_add("voyage_crew", "سامي", position_ids=[p1, p2])
        self.assertEqual(sorted(sv.person_position_ids(pid)), sorted([p1, p2]))
        self.assertIn(pid, [h["person_id"] for h in sv.position_holders(p1)])             # يظهر ضمن الأشخاص التابعين للعمل
        sv.set_position_holders(p1, [])                                                  # من جهة العمل الإضافي
        self.assertEqual(sv.person_position_ids(pid), [p2])
        sv.set_person_positions(pid, [p1])                                               # من جهة الشخص
        self.assertEqual(sv.person_position_ids(pid), [p1])
        with Session() as s:
            rows = s.scalars(select(PositionPerson).where(PositionPerson.person_id == pid)).all()
        self.assertEqual((len(rows), sum(r.valid_to is None for r in rows)), (3, 1))     # التاريخ محفوظ ولا حذف
        self.assertEqual(sv.person_positions_map()[pid], ["المتابعة"])

    def test_person_update_keeps_positions_when_not_passed_and_updates_when_passed(self):
        p1 = sv.lookup_add("position", "المتابعة")
        sv.lookup_update("person", self.main, "أحمد", position_ids=[p1])
        sv.lookup_update("person", self.main, "أحمد بدر")                                # None = بلا تغيير
        self.assertEqual(sv.person_position_ids(self.main), [p1])
        sv.lookup_update("person", self.main, "أحمد بدر", position_ids=[])
        self.assertEqual(sv.person_position_ids(self.main), [])

    def test_inactive_position_or_unknown_position_rejected(self):
        p1 = sv.lookup_add("position", "المتابعة")
        sv.lookup_set_active("position", p1, False)
        with self.assertRaises(AppError):
            sv.set_person_positions(self.main, [p1])
        with self.assertRaises(AppError):
            sv.set_person_positions(self.main, [99999])

    def test_viewer_cannot_manage_lists_or_positions(self):
        login("viewer")
        with self.assertRaises(PermissionDenied):
            sv.lookup_add("voyage_crew", "جديد")
        with self.assertRaises(PermissionDenied):
            sv.set_person_positions(self.main, [])
        self.assertEqual(self.names("voyage_crew"), ["بلال", "جمال"])                    # لكنه يرى القوائم (للقراءة)


try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except Exception:                                              # pragma: no cover
    HAVE_QT = False


@unittest.skipUnless(HAVE_DB and HAVE_QT, "يحتاج SQLAlchemy وPySide6")
class TestListsUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        sv.init_app()

    def setUp(self):
        with Session() as s, s.begin():
            for t in reversed(Base.metadata.sorted_tables):
                if t.name != "users":
                    s.execute(t.delete())
        login()
        self.pos = sv.lookup_add("position", "المتابعة")
        self.main = sv.lookup_add("person", "أحمد", rank="رائد")
        self.voy = sv.lookup_add("voyage_crew", "بلال", rank="نقيب", position_ids=[self.pos])

    def test_dialog_and_panel_for_voyage_crew(self):
        from app.ui import LookupEditDialog, LookupPanel
        dlg = LookupEditDialog(None, "voyage_crew", "طاقم السفينة أثناء طلعات الإبحار")
        dlg.name.setText("جديد"); dlg.rank.setText("ملازم"); dlg.positions.set_value([self.pos]); dlg.in_both.setChecked(True)
        v = dlg.values()
        self.assertEqual((v["position_ids"], v["in_both"], v["specialty"]), ([self.pos], True, None))
        panel = LookupPanel("voyage_crew", "طاقم السفينة أثناء طلعات الإبحار")
        panel.refresh()
        self.assertEqual(panel.table.rowCount(), 1)
        self.assertEqual(panel.table.horizontalHeaderItem(0).text(), "الرتبة / الاسم")
        self.assertEqual(panel.table.item(0, 0).text(), "نقيب / بلال")
        self.assertEqual(panel.table.horizontalHeaderItem(5).text(), "الأعمال الإضافية")
        self.assertEqual(panel.table.item(0, 5).text(), "المتابعة")

    def test_members_dialog_lists_voyage_crew_only(self):
        from app.ui_voyages import VoyageMembersDialog
        d = VoyageMembersDialog(None)
        texts = [d.list.item(i).text() for i in range(d.list.count())]
        self.assertEqual(len(texts), 1)
        self.assertTrue(texts[0].startswith("نقيب / بلال"))

    def test_distribution_pickers_do_not_offer_voyage_only_people(self):
        from app.ui import MultiSelect
        ms = MultiSelect("person", "الضباط")
        self.assertEqual(sorted(ms._objs), [self.main])


if __name__ == "__main__":
    unittest.main()
