"""فحوص ثابتة (AST) لا تحتاج SQLAlchemy ولا PySide6: تمنع أخطاء مواضع المُزيِّنات (decorators) عند تعديل الملفات.
حدث سابقًا أن نُقل @event.listens_for من دالة الحماية إلى دالة أخرى بعد إدخال كود قبلها، والكود ما زال يُترجَم بلا خطأ.
التشغيل:  python -m unittest tests.test_static_guards -v"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"


def decorated(source: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.setdefault(node.name, []).extend(ast.unparse(d) for d in node.decorator_list)
    return out


def listeners(source: str) -> list[str]:
    return sorted(name for name, decos in decorated(source).items() if any("listens_for" in d for d in decos))


class TestDecoratorPlacement(unittest.TestCase):
    def test_voyage_delete_guard_keeps_its_listener(self):
        src = (APP / "voyages.py").read_text(encoding="utf-8")
        self.assertEqual(listeners(src), ["_guard_voyage_delete"])

    def test_detector_catches_a_misplaced_decorator(self):
        src = ('from sqlalchemy import event\n@event.listens_for(S, "before_flush")\ndef helper(a): pass\n'
               'def _guard_voyage_delete(session, _c, _i): pass\n')
        self.assertNotEqual(listeners(src), ["_guard_voyage_delete"])

    def test_no_class_is_decorated_with_safe(self):
        for path in sorted(APP.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ClassDef):
                    self.assertFalse([d for d in node.decorator_list if ast.unparse(d) == "safe"], f"{path.name}:{node.name}")

    def test_voyage_actions_keep_safe(self):
        decos = decorated((APP / "ui_voyages.py").read_text(encoding="utf-8"))
        for name in ("act_set_crew", "act_open_crew", "act_remove_crew", "act_edit_members"):
            self.assertIn("safe", decos[name], name)

    def test_helpers_are_not_listeners(self):
        decos = decorated((APP / "voyages.py").read_text(encoding="utf-8"))
        for name in ("_member_dicts", "get_members", "add_member", "remove_member", "set_members"):
            self.assertEqual(decos[name], [], name)


if __name__ == "__main__":
    unittest.main()
