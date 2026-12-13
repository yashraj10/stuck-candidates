"""The engine in core/ works on its own: it imports nothing that builds pages (render/) or serves them (web/)."""
import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "stuck_candidates"


def imported_modules(path: Path) -> list[str]:
    """Every module a file imports, with relative imports written out from the package root."""
    parts = path.relative_to(PACKAGE.parent).with_suffix("").parts  # e.g. ("stuck_candidates", "core", "rules")
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = list(parts[:-node.level]) if node.level else []
            module = ".".join(base + ([node.module] if node.module else []))
            found += [module] if node.module else [f"{module}.{alias.name}" for alias in node.names]
    return found


class LayersTest(unittest.TestCase):
    def test_core_imports_nothing_from_render_or_web(self):
        files = sorted((PACKAGE / "core").glob("*.py"))
        self.assertTrue(files)
        for path in files:
            for module in imported_modules(path):
                with self.subTest(file=path.name, module=module):
                    self.assertFalse(module.startswith(("stuck_candidates.render", "stuck_candidates.web")))

    def test_the_check_sees_relative_imports(self):
        summary = imported_modules(PACKAGE / "render" / "summary.py")
        self.assertIn("stuck_candidates.core.config", summary)
        self.assertIn("stuck_candidates.render.drafts", summary)


if __name__ == "__main__":
    unittest.main()
