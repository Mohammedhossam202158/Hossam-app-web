"""المرحلة 4 (الخطة الجديدة): كشف طاقم السفينة — تصنيفات الطاقم، الرتبة بجوار الاسم، اختيار المشاركين، إحصائيات الطلعة،
والحفاظ على كشوف الطاقم القديمة. الترحيل 22 على sqlite3 فقط؛ والباقي على قاعدة حقيقية مؤقتة وواجهة بلا شاشة."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CORRESPONDENCE_DATA_DIR", str(Path(tempfile.mkdtemp(prefix="corr_test_")) / "data"))

from app import migrations, textutil  # noqa: E402
from tests.test_phase2_migration import legacy_db_at  # noqa: E402


class TestPureHelpers(unittest.TestCase):
    def test_person_label_puts_rank_before_name(self):
        self.assertEqual(textutil.person_label("رائد", "أحمد"), "رائد / أحمد")
        self.assertEqual(textutil.person_label("", "أحمد"), "أحمد")
        self.assertEqual(textutil.person_label(None, " أحمد "), "أحمد")

    def test_three_categories(self):
        self.assertEqual(list(textutil.CREW_CATEGORIES.values()), ["الضباط", "الأفراد", "الدرجات الأخرى"])


class TestMigration22(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mig22_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = legacy_db_at(21, self.tmp)
        conn = sqlite3.connect(self.db)
        for i, (name, rank) in enumerate((("أحمد", "رائد"), ("بلال", ""), ("كمال", "رقيب")), 1):
            conn.execute("INSERT INTO persons (name, is_active, created_at, rank, specialty) VALUES (?, 1, '2026-01-01 00:00:00', ?, 'س')", (name, rank))
        conn.commit(); conn.close()

    def test_existing_persons_become_officers_and_nothing_is_lost(self):
        self.assertIsNotNone(migrations.run(self.db, self.tmp / "b"))
        conn = sqlite3.connect(self.db)
        rows = conn.execute("SELECT name, rank, specialty, crew_category FROM persons ORDER BY id").fetchall()
        self.assertEqual(rows, [("أحمد", "رائد", "س", "officer"), ("بلال", "", "س", "officer"), ("كمال", "رقيب", "س", "officer")])
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], migrations.LATEST)
        conn.execute("INSERT INTO persons (name, is_active, created_at) VALUES ('جديد', 1, '2026-01-01 00:00:00')")
        self.assertEqual(conn.execute("SELECT crew_category FROM persons WHERE name='جديد'").fetchone()[0], "other")     # الافتراضي
        conn.close()

    def test_rerun_is_safe(self):
        migrations.run(self.db, self.tmp / "b")
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE persons SET crew_category='enlisted' WHERE name='كمال'"); conn.commit(); conn.close()
        migrations.run(self.db, self.tmp / "b2")
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT crew_category FROM persons WHERE name='كمال'").fetchone()[0], "enlisted")
        conn.close()


try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:                                                           # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    from sqlalchemy import select, text

    from app import clock, crew_stats, services as sv, voyages as vo
    from app.database import Base, Session, Voyage, VoyageCategory
    from app.security import AppError, PermissionDenied

PW = "secret123"


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestCrewRoster(unittest.TestCase):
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
        sv.create_user("viewer1", "مشاهد", PW, "viewer")
        self.b1 = sv.lookup_add("branch", "فرع 1")
        self.o1 = sv.lookup_add("person", "أحمد", self.b1, rank="رائد", crew_category="officer", in_both=True)
        self.o2 = sv.lookup_add("person", "بلال", self.b1, rank="نقيب", crew_category="officer", in_both=True)
        self.e1 = sv.lookup_add("person", "كمال", self.b1, rank="رقيب", crew_category="enlisted", in_both=True)
        self.e2 = sv.lookup_add("person", "سالم", rank="عريف", crew_category="enlisted", in_both=True)
        self.x1 = sv.lookup_add("person", "نبيل", crew_category="other", in_both=True)
        with Session() as s, s.begin():
            cat = VoyageCategory(name="تدريب")
            s.add(cat); s.flush()
            self.cat = cat.id
        self.vid = self.new_voyage("طلعة 1")

    def as_user(self, username):
        ok, msg = sv.authenticate(username, PW)
        self.assertTrue(ok, msg)
        if username == "admin":                              # المدير يرى الكل بالاختيار «عرض جميع البيانات» (الافتراضي: ما يخص حسابه فقط)
            from app import viewscope
            viewscope.set_mode("all")

    def new_voyage(self, name, **extra):
        start = clock.now() - timedelta(days=3)
        data = {"name": name, "category_id": self.cat, "topic": "موضوع", "start_at": start.replace(second=0, microsecond=0),
                "end_at": (start + timedelta(hours=8)).replace(second=0, microsecond=0), "sea_hours": "8", "nautical_miles": "40"}
        data.update(extra)
        return vo.save_voyage(data)

    # ---- الأشخاص والرتب والتصنيف
    def test_person_saved_with_category_and_rank_and_default(self):
        with Session() as s:
            from app.database import Person
            p = s.get(Person, self.o1)
            self.assertEqual((p.crew_category, p.rank, p.label), ("officer", "رائد", "رائد / أحمد"))
            self.assertEqual(s.get(Person, self.x1).label, "نبيل")                       # بلا رتبة: الاسم فقط
        default = sv.lookup_add("person", "جديد", in_both=True)
        with Session() as s:
            self.assertEqual(s.get(Person, default).crew_category, "other")               # الافتراضي: الدرجات الأخرى

    def test_invalid_category_is_rejected(self):
        with self.assertRaises(AppError):
            sv.lookup_add("person", "خطأ", crew_category="captain", in_both=True)
        with self.assertRaises(AppError):
            sv.lookup_update("person", self.o1, "أحمد", crew_category="zzz")

    def test_update_changes_rank_and_category_and_none_means_unchanged(self):
        sv.lookup_update("person", self.o1, "أحمد", rank="مقدم", crew_category="enlisted")
        with Session() as s:
            from app.database import Person
            p = s.get(Person, self.o1)
            self.assertEqual((p.rank, p.crew_category), ("مقدم", "enlisted"))
        sv.lookup_update("person", self.o1, "أحمد")                                      # بلا تمرير: لا تغيير
        with Session() as s:
            from app.database import Person
            p = s.get(Person, self.o1)
            self.assertEqual((p.rank, p.crew_category), ("مقدم", "enlisted"))

    def test_viewer_cannot_manage_crew_list(self):
        self.as_user("viewer1")
        with self.assertRaises(PermissionDenied):
            sv.lookup_add("person", "ممنوع", crew_category="officer", in_both=True)
        with self.assertRaises(PermissionDenied):
            sv.lookup_update("person", self.o1, "أحمد", crew_category="other")

    def test_rank_shown_next_to_name_in_lists_and_labels(self):
        by_id = {p.id: p.label for p in sv.lookup_list("person", False)}
        self.assertEqual(by_id[self.o1], "رائد / أحمد")
        self.assertEqual(by_id[self.x1], "نبيل")
        self.assertEqual(sv.position_holders.__name__, "position_holders")
        pos = sv.lookup_add("position", "رئيس الشعبة")
        sv.set_position_holders(pos, [self.o1])
        self.assertEqual(sv.position_holders(pos)[0]["name"], "رائد / أحمد")

    # ---- اختيار الطاقم وتعديله
    def test_members_are_real_relations_with_label_and_category(self):
        vo.set_members(self.vid, [self.o1, self.e1, self.x1])
        ms = {m["person_id"]: m for m in vo.get_members(self.vid)}
        self.assertEqual(set(ms), {self.o1, self.e1, self.x1})
        self.assertEqual((ms[self.o1]["label"], ms[self.o1]["category_label"]), ("رائد / أحمد", "الضباط"))
        self.assertEqual(ms[self.e1]["crew_category"], "enlisted")

    def test_crew_stats_per_voyage(self):
        vo.set_members(self.vid, [self.o1, self.o2, self.e1, self.e2, self.x1])
        crew = vo.get_voyage(self.vid)["crew"]
        self.assertEqual(crew, {"officer": 2, "enlisted": 2, "other": 1, "total": 5})
        self.assertEqual(vo.crew_text(crew), "ضباط: 2 — أفراد: 2 — درجات أخرى: 1 — الإجمالي: 5")
        self.assertEqual(vo.get_voyage(self.new_voyage("فارغة"))["crew"], {"officer": 0, "enlisted": 0, "other": 0, "total": 0})

    def test_stats_follow_edits_and_do_not_change_other_voyages(self):
        other = self.new_voyage("طلعة 2")
        vo.set_members(self.vid, [self.o1, self.e1])
        vo.set_members(other, [self.o1, self.o2, self.x1])
        vo.set_members(self.vid, [self.e1])                                              # إزالة الضابط من الأولى فقط
        self.assertEqual(vo.get_voyage(self.vid)["crew"]["total"], 1)
        self.assertEqual(vo.get_voyage(self.vid)["crew"]["officer"], 0)
        self.assertEqual(vo.get_voyage(other)["crew"], {"officer": 2, "enlisted": 0, "other": 1, "total": 3})
        st = {e["person_id"]: e for e in vo.person_statistics(include_zero=True)["persons"]}
        self.assertEqual(st[self.o1]["count"], 1)                                        # أحمد: الثانية فقط
        self.assertEqual(st[self.e1]["count"], 1)
        self.assertEqual(st[self.o1]["label"], "رائد / أحمد")

    def test_category_change_updates_stats_and_keeps_relations(self):
        vo.set_members(self.vid, [self.o1])
        sv.lookup_update("person", self.o1, "أحمد", crew_category="enlisted")
        self.assertEqual(vo.get_voyage(self.vid)["crew"], {"officer": 0, "enlisted": 1, "other": 0, "total": 1})
        self.assertEqual([m["person_id"] for m in vo.get_members(self.vid)], [self.o1])

    def test_voyage_form_saves_members_with_voyage(self):
        vid = self.new_voyage("بالطاقم", member_ids=[self.o1, self.e1])
        self.assertEqual({m["person_id"] for m in vo.get_members(vid)}, {self.o1, self.e1})
        start = clock.now() - timedelta(days=2)
        base = {"name": "بالطاقم", "category_id": self.cat, "topic": "موضوع", "start_at": start.replace(second=0, microsecond=0),
                "end_at": (start + timedelta(hours=4)).replace(second=0, microsecond=0), "sea_hours": "4", "nautical_miles": "10"}
        vo.save_voyage(dict(base), vid)                                                  # بلا member_ids: لا يُمس المشاركون
        self.assertEqual(len(vo.get_members(vid)), 2)
        vo.save_voyage(dict(base, member_ids=[self.o2]), vid)                           # تعديل بعد التسجيل
        self.assertEqual([m["person_id"] for m in vo.get_members(vid)], [self.o2])
        vo.save_voyage(dict(base, member_ids=[]), vid)                                  # قائمة فارغة = إزالة الكل بقرار صريح
        self.assertEqual(vo.get_members(vid), [])

    def test_inactive_person_cannot_be_newly_added_but_kept_if_already_member(self):
        vo.set_members(self.vid, [self.e2])
        sv.lookup_set_active("person", self.e2, False)
        vo.set_members(self.vid, [self.e2, self.o1])                                     # الموجود يبقى
        self.assertEqual({m["person_id"] for m in vo.get_members(self.vid)}, {self.e2, self.o1})
        sv.lookup_set_active("person", self.x1, False)
        with self.assertRaises(AppError):
            vo.set_members(self.vid, [self.e2, self.x1])

    def test_old_crew_list_attachment_is_preserved(self):
        vo.set_crew_list(self.vid, "https://example.com/crew.pdf") if hasattr(vo, "set_crew_list") else None
        before = vo.get_voyage(self.vid)["crew_list_link"]
        vo.set_members(self.vid, [self.o1, self.e1])
        vo.set_members(self.vid, [])
        self.assertEqual(vo.get_voyage(self.vid)["crew_list_link"], before)

    def test_export_person_statistics_uses_label_and_category(self):
        vo.set_members(self.vid, [self.o1, self.e1])
        path = vo.export_person_statistics()
        import pandas as pd
        df = pd.read_excel(path, sheet_name="ملخص الأفراد")
        self.assertIn("رائد / أحمد", set(df["الفرد"]))
        self.assertEqual(set(df["التصنيف"]), {"الضباط", "الأفراد"})

    def test_person_edit_form_has_no_extra_duties_field_and_rank_first(self):
        src = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
        a = src.index("class LookupEditDialog"); b = src.index("class LookupPanel")
        dlg = src[a:b]
        self.assertNotIn('("العمل الإضافي / الاختصاص"', dlg)
        self.assertLess(dlg.index('("التصنيف *", self.crew_category), ("الرتبة", self.rank)'), dlg.index('"الاسم *"'))   # الرتبة قبل الاسم
        self.assertIn("class PositionPerson", (ROOT / "app" / "database.py").read_text(encoding="utf-8"))               # نظام الأعمال الإضافية قائم


@unittest.skipUnless(HAVE_DB, "يحتاج SQLAlchemy")
class TestCrewDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:                                                       # pragma: no cover
            raise unittest.SkipTest("يحتاج PySide6")
        cls.app = QApplication.instance() or QApplication([])
        sv.init_app()

    def setUp(self):
        self.h = TestCrewRoster("test_three" if False else "test_person_saved_with_category_and_rank_and_default")
        self.h.setUp()

    def dialog(self, selected=None, voyage_id=None):
        from app.ui_voyages import VoyageMembersDialog
        return VoyageMembersDialog(None, voyage_id, selected)

    def test_dialog_lists_all_persons_grouped_with_rank_and_category(self):
        d = self.dialog()
        texts = [d.list.item(i).text() for i in range(d.list.count())]
        self.assertEqual(len(texts), 5)
        self.assertTrue(texts[0].startswith(("رائد / أحمد", "نقيب / بلال")))                   # الضباط أولًا ثم الأفراد ثم الأخرى
        self.assertIn("الدرجات الأخرى", texts[-1])
        self.assertEqual(d.ids(), [])

    def test_select_all_and_clear_all_and_single_toggle(self):
        d = self.dialog()
        d.select_all()
        self.assertEqual(len(d.ids()), 5)
        d.clear_all()
        self.assertEqual(d.ids(), [])
        from PySide6.QtCore import Qt
        d.list.item(0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(len(d.ids()), 1)
        d.list.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(d.ids(), [])

    def test_search_by_name_or_rank_and_select_all_applies_to_visible_only(self):
        d = self.dialog()
        d.search.setText("رقيب")
        visible = [i for i in range(d.list.count()) if not d.list.item(i).isHidden()]
        self.assertEqual(len(visible), 1)
        d.search.setText("بلال")
        self.assertEqual(len([i for i in range(d.list.count()) if not d.list.item(i).isHidden()]), 1)
        d.search.setText("")
        d.category.setCurrentIndex(d.category.findData("enlisted"))
        d.select_all()
        self.assertEqual(len(d.ids()), 2)                                              # الأفراد فقط
        d.category.setCurrentIndex(0)
        self.assertEqual(len(d.ids()), 2)                                              # الإخفاء لا يُلغي الاختيار
        self.assertIn("أفراد: 2", d.count.text())

    def test_dialog_preselects_current_members_and_new_voyage_dialog_holds_ids(self):
        vo.set_members(self.h.vid, [self.h.o1, self.h.x1])
        self.assertEqual(sorted(self.dialog(voyage_id=self.h.vid).ids()), sorted([self.h.o1, self.h.x1]))
        self.assertEqual(self.dialog(selected=[self.h.e1]).ids(), [self.h.e1])

    def test_voyage_dialog_saves_selected_crew(self):
        from app.ui_voyages import VoyageDialog
        dlg = VoyageDialog(None)
        dlg.name.setText("من النموذج"); dlg.topic.setPlainText("موضوع")
        dlg.category.set_value(self.h.cat, "تدريب")
        dlg.member_ids = [self.h.o1, self.h.e1, self.h.x1]
        dlg.hours.setText("5"); dlg.miles.setText("20")
        with mock.patch("app.ui_voyages.ask", return_value=True):
            dlg.save()
        self.assertIsNotNone(dlg.saved_id)
        self.assertEqual(vo.get_voyage(dlg.saved_id)["crew"]["total"], 3)

    def test_roster_dialog_and_panel(self):
        from app.ui import LookupEditDialog, LookupPanel
        dlg = LookupEditDialog(None, "person", "طاقم السفينة")
        self.assertEqual([dlg.crew_category.itemText(i) for i in range(3)], ["الضباط", "الأفراد", "الدرجات الأخرى"])
        dlg.name.setText("جديد"); dlg.rank.setText("ملازم"); dlg.crew_category.setCurrentIndex(1)
        v = dlg.values()
        self.assertEqual((v["rank"], v["crew_category"], v["specialty"]), ("ملازم", "enlisted", None))
        panel = LookupPanel("person", "طاقم السفينة")
        panel.refresh()
        self.assertEqual(panel.table.rowCount(), 5)
        panel.category_filter.setCurrentIndex(panel.category_filter.findData("officer"))
        self.assertEqual(panel.table.rowCount(), 2)
        self.assertEqual(panel.table.horizontalHeaderItem(2).text(), "التصنيف")


if __name__ == "__main__":
    unittest.main()
