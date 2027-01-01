"""Flag new patch writers for review against documentation/agents/ARCHITECTURE.md."""

import ast
from pathlib import Path
import unittest


def view_writes(function):
    """Find direct edits and simple local aliases. Helper calls still need review."""
    aliases = set()
    mutators = {"append", "extend", "insert", "clear", "pop", "remove", "sort", "reverse",
                "update", "setdefault", "add", "discard"}

    def shared(expr):
        while isinstance(expr, ast.Subscript):
            expr = expr.value
        if isinstance(expr, ast.Name):
            return expr.id in aliases
        return isinstance(expr, ast.Attribute) and expr.attr in {"selected_modules", "connections", "page_records"}

    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and shared(node.value):
            for target in node.targets:
                aliases.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    for node in ast.walk(function):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if shared(node):
                yield node.lineno
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in mutators and shared(node.func.value):
                yield node.lineno


class TestEditorOwnership(unittest.TestCase):
    def test_views_leave_patch_writes_to_document(self):
        interface = Path(__file__).resolve().parents[1] / "interface"
        exceptions = {
            "PatchBuilderEditor.__init__", "PatchBuilderEditor._load_patch_modules",
            "PatchBuilderEditor._init_new_patch_defaults", "RoutingEditor._load_live_modules",
            "SimpleRouting.__init__",  # self.connections is a QPushButton.
        }
        unexpected = []
        for path in interface.glob("*.py"):
            if path.stem in {"routing_document", "routing_options"}:
                continue
            source = path.read_text(encoding="utf-8")
            if not any(field in source for field in (".selected_modules", ".connections", ".page_records")):
                continue
            for owner in ast.parse(source).body:
                for node in owner.body if isinstance(owner, ast.ClassDef) else [owner]:
                    if not isinstance(node, ast.FunctionDef):
                        continue
                    name = f"{owner.name}.{node.name}" if isinstance(owner, ast.ClassDef) else node.name
                    if name not in exceptions:
                        for line in view_writes(node):
                            unexpected.append(f"{path.name}:{line} in {name}")
        self.assertEqual(unexpected, [], "Review new writes against the editor ownership inventory.")
