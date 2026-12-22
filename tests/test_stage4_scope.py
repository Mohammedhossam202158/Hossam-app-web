"""المرحلة 4 (التطوير الإضافي): نطاق العرض الموحّد في كل الشاشات.
- زر واحد في الشريط العلوي المشترك (ScopeToggle) وكل الصفحات تتبعه (follow_scope) بلا أزرار مكررة داخلها.
- التطبيق في الخدمات/الاستعلامات: Filters.scoped (المكاتبات والإشارات والعدادات والتقارير والتصدير) وscoped= في الزيارات والطلعات وإحصاءاتها.
- بلا تكرار، والقوائم المرجعية والنسخ الاحتياطي لا تتأثر، والنطاق لا يمنح صلاحيات.
الاختبارات الثابتة تعمل بلا مكتبات؛ اختبارات البيانات تحتاج SQLAlchemy وPySide6 (تُتخطّى لو غير مثبتة)."""
import ast
import re
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def text_of(file: str) -> str:
    return (ROOT / "app" / file).read_text(encoding="utf-8")


def source_of(file: str, name: str, cls: str | None = None) -> str:
    text = text_of(file)
    tree = ast.parse(text)
    scope = tree.body
    if cls:
        scope = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls).body
    node = next(n for n in scope if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return ast.get_source_segment(text, node)


class TestStaticGuards(unittest.TestCase):
    def test_one_toggle_in_main_window_and_none_inside_pages(self):
        self.assertIn("ScopeToggle()", source_of("ui.py", "MainWindow"))
        for f in ("ui_dashboard.py", "ui_distribution.py", "ui_visits.py", "ui_voyages.py"):
            self.assertNotIn("ScopeToggle(", text_of(f), f)
        self.assertEqual(len(re.findall(r"ScopeToggle\(", text_of("ui.py"))), 1)

    def test_every_data_page_follows_the_shared_toggle(self):
        for f, cls in (("ui.py", "ListPage"), ("ui_dashboard.py", "DashboardPage"), ("ui_dashboard.py", "PendingPage"),
                       ("ui_dashboard.py", "NotificationsPage"), ("ui_distribution.py", "ElectronicDistributionsPage"),
                       ("ui_visits.py", "VisitsPage"), ("ui_voyages.py", "VoyagesPage")):
            self.assertIn("follow_scope(self", source_of(f, cls), cls)

    def test_reference_pages_do_not_follow_scope(self):
        for f, cls in (("ui.py", "ListsPage"), ("ui.py", "BackupPage")):
            src = source_of(f, cls)
            self.assertNotIn("follow_scope", src, cls)
            self.assertNotIn("scoped", src, cls)
        for fn in ("lookup_list", "lookup_add", "lookup_update"):
            self.assertNotIn("viewscope", source_of("services.py", fn), fn)

    def test_ui_screens_pass_scoped(self):
        self.assertIn("scoped=True", source_of("ui.py", "filters", "FilterPanel"))
        self.assertEqual(len(re.findall(r"reports\.Filters\(scoped=True\)", source_of("ui.py", "MainWindow"))), 2)
        self.assertIn("list_visits(self.search_box.text(), scoped=True)", text_of("ui_visits.py"))
        voy = text_of("ui_voyages.py")
        for needle in ("with_links=True, scoped=True)", '"scoped": True,', "self.date_to.date().toPython(), scoped=True,"):   # المرحلة 7: بعدها voyage_ids
            self.assertIn(needle, voy)
        dash = text_of("ui_dashboard.py")
        self.assertEqual(len(re.findall(r"vs\.summary\(scoped=True\)", dash)), 2)
        self.assertEqual(len(re.findall(r'vo\.statistics\("all", scoped=True\)', dash)), 2)

    def test_pickers_stay_unscoped(self):
        self.assertNotIn("scoped", re.search(r'res = reports\.search_records\(reports\.Filters\(text=text, ctype="صادر"\)[^\n]*', text_of("ui.py")).group(0))
        self.assertIn("for v in vs.list_visits():", text_of("ui_visits.py"))                     # منتقي ربط السجل بزيارة: كل الزيارات
        self.assertIn("scoped: bool = False", source_of("visits.py", "list_visits"))               # الافتراضي بلا قصر: التنبيهات الداخلية تحتاج الكل
        self.assertIn("scoped: bool = False", source_of("voyages.py", "list_voyages"))

    def test_scoped_is_not_a_user_filter(self):
        self.assertIn("scoped: bool = False", source_of("reports.py", "Filters"))
        self.assertIn("scoped=False) == reports.Filters()", text_of("ui_dashboard.py"))             # لا يُحتسب فلترًا فعّالًا في مركز المتابعة
        self.assertIn("if f.scoped:", source_of("reports.py", "_apply_sql"))

    def test_scope_never_touches_permissions(self):
        for f in ("security.py", "dist_rules.py"):
            self.assertNotIn("viewscope", text_of(f), f)
        self.assertIn('require("view")', source_of("viewscope.py", "set_mode"))


try:
    from PySide6.QtWidgets import QApplication  # noqa: F401
    from tests.test_final3_view_scope import ATT, Base3, rec
    from app import reports, security, services as sv, viewscope, visits as vs, voyages as vo
    from app.security import PermissionDenied
    HAVE_ALL = True
except Exception:                                              # pragma: no cover
    HAVE_ALL = False
    Base3 = unittest.TestCase


@unittest.skipUnless(HAVE_ALL, "يحتاج SQLAlchemy وPySide6")
class TestScopedData(Base3):
    def setUp(self):
        super().setUp()
        self.login("admin")
        t = lambda kind, number, **targets: sv.save(rec(number=number, title=f"موضوع {number}"), None, ATT, [], kind, targets=targets)   # noqa: E731
        self.c_mine = t("correspondence", "M1", person=[self.p1], branch=[self.b1], position=[self.pos])      # ثلاث طرق لنفس الحساب
        self.c_p3 = t("correspondence", "P3", person=[self.p3])
        self.c_b2 = t("correspondence", "B2", branch=[self.b2])
        self.c_none = t("correspondence", "N0")
        self.s_mine = t("signal", "SM", department=[self.d1])
        self.s_other = t("signal", "SO", person=[self.p3])

    def ids(self, kind="correspondence", **kw):
        res = reports.search_records(reports.Filters(scoped=True), kind, limit=None)
        return {r.id for r in res.rows}, res

    def test_correspondences_follow_the_account_without_duplicates(self):
        for user, expected in (("u_p1", {self.c_mine}), ("u_p3", {self.c_p3}), ("u_b2", {self.c_b2}), ("viewer1", set()), ("admin", set())):
            self.login(user)
            got, res = self.ids()
            self.assertEqual(got, expected, user)
            self.assertEqual(res.total, len(expected), user)                  # بلا تكرار رغم تعدد طرق الربط

    def test_signals_follow_the_account_too(self):
        self.login("u_p1")
        self.assertEqual(self.ids("signal")[0], {self.s_mine})
        self.login("u_p3")
        self.assertEqual(self.ids("signal")[0], {self.s_other})

    def test_all_mode_shows_everything_for_every_role(self):
        everyone = {self.c_mine, self.c_p3, self.c_b2, self.c_none}
        for user in ("admin", "u_p1", "editor1", "viewer1"):
            self.login(user, "all")
            self.assertEqual(self.ids()[0], everyone, user)

    def test_unscoped_default_is_never_restricted(self):
        self.login("viewer1")                                                    # mine + بلا ربط
        res = reports.search_records(reports.Filters(), "correspondence", limit=None)
        self.assertEqual(len(res.rows), 4)                                       # الاختيارات الداخلية ومنتقيات الربط تحتاج الكل

    def test_counters_and_export_match_the_scoped_list(self):
        self.login("u_p1")
        f = reports.Filters(scoped=True)
        self.assertEqual(reports.seen_counts(f, "correspondence")["all"], 1)
        self.assertIn("ما يخص حسابي", reports._describe_filters(f))                # التصدير يذكر أنه جزئي
        self.assertNotIn("ما يخص حسابي", reports._describe_filters(reports.Filters()))
        self.login("u_p1", "all")
        self.assertEqual(reports.seen_counts(f, "correspondence")["all"], 4)
        self.assertNotIn("ما يخص حسابي", reports._describe_filters(f))

    def test_scope_does_not_change_permissions_or_saving(self):
        self.login("viewer1", "all")
        with self.assertRaises(PermissionDenied):
            sv.save(rec(number="X9"), None, ATT, [], "correspondence")           # المشاهد يبقى مشاهدًا ولو «عرض الكل»
        self.login("editor1", "mine")
        rid = sv.save(rec(number="X10"), None, ATT, [], "correspondence", targets={"person": [self.p1]})   # الحفظ لا يتأثر بالتصفية
        self.login("admin", "all")
        self.assertIn(rid, {r.id for r in reports.search_records(reports.Filters(), "correspondence", limit=None).rows})

    def test_visits_and_voyages_scoped_lists_and_stats(self):
        self.login("admin")
        comp = sv.lookup_add("company", "ش")
        from app import clock
        d = clock.now().date()
        mk = lambda subj, tg: vs.save_visit({"company_id": comp, "subject": subj, "start_date": d - timedelta(days=3), "end_date": d - timedelta(days=2)}, None, tg)   # noqa: E731
        v_mine, v_oth = mk("لي", {"branch": [self.b1]}), mk("لغيري", {"branch": [self.b2]})
        cat = sv.lookup_add("voyage_category", "تدريب")
        now = clock.now()
        mkv = lambda name, members: vo.save_voyage({"name": name, "category_id": cat, "topic": "م", "start_at": now - timedelta(days=3),   # noqa: E731
                                                     "end_at": now - timedelta(days=3) + timedelta(hours=5), "sea_hours": "5", "nautical_miles": "10",
                                                     "member_ids": members})
        g_mine, g_oth = mkv("طلعتي", [self.p1]), mkv("طلعة غيري", [self.p3])
        self.login("u_p1")
        self.assertEqual({v["id"] for v in vs.list_visits(scoped=True)}, {v_mine})
        self.assertEqual({v["id"] for v in vs.list_visits()}, {v_mine, v_oth})                       # بلا scoped: الكل (للمنتقيات)
        self.assertEqual({v["id"] for v in vo.list_voyages(scoped=True)}, {g_mine})
        self.assertEqual(vo.statistics("all", scoped=True)["lifetime"]["count"], 1)
        self.assertEqual(vo.statistics("all")["lifetime"]["count"], 2)
        self.assertEqual([p["person_id"] for p in vo.person_statistics(scoped=True)["persons"]], [self.p1])
        self.login("u_p1", "all")
        self.assertEqual({v["id"] for v in vs.list_visits(scoped=True)}, {v_mine, v_oth})
        self.assertEqual(vo.statistics("all", scoped=True)["lifetime"]["count"], 2)

    def test_reference_lists_ignore_the_scope(self):
        self.login("viewer1", "mine")                                           # حساب بلا ربط في وضع «حسابي»
        self.assertEqual(len(sv.lookup_list("branch")), 2)
        self.assertEqual(len(sv.lookup_list("person")), 3)
        self.assertEqual(len(sv.lookup_list("position")), 1)

    def test_main_window_has_the_only_toggle_and_it_drives_pages(self):
        from unittest import mock
        from app import ui
        from app.ui_scope import ScopeToggle
        self.login("viewer1")
        with mock.patch.object(sv, "auto_backup", return_value=None), mock.patch.object(sv, "weekly_backup", return_value=None):
            win = ui.MainWindow()
        self.assertEqual(len(win.findChildren(ScopeToggle)), 1)                  # واحد فقط في النافذة كلها
        self.assertEqual(win.scope.mode(), "mine")
        win.scope.bar.buttons["all"].click()
        self.assertEqual(viewscope.get_mode(), "all")
        win.deleteLater()


if __name__ == "__main__":
    unittest.main()
