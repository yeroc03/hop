"""Who may use whom. hop (the .hop language, and reading and writing compose files) is on its
way to a repository of its own, so it stands on hopper's spec alone; hopper-yard stands on hop.
"""
import ast
import sys
import unittest

import helpers

ROOT = helpers.TESTS.parent


def imports(package: str) -> dict[str, set[str]]:
    """Every module a package's files import, by its full name: {name: the files that do}."""
    found: dict[str, set[str]] = {}
    for path in sorted((ROOT / package).rglob("*.py")):
        inside = list(path.relative_to(ROOT).with_suffix("").parts[:-1])
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = inside[:len(inside) - node.level + 1] if node.level else []
                module = ".".join([*base, *([node.module] if node.module else [])])
                names = [f"{module}.{alias.name}" for alias in node.names]
            for name in names:
                found.setdefault(name, set()).add(str(path.relative_to(ROOT)))
    assert found, f"there's no package called {package} here"
    return found


class HopTests(unittest.TestCase):
    def test_hop_uses_hopper_s_spec_yaml_edit_and_nothing_else(self):
        for name, files in imports("hop").items():
            top = name.split(".")[0]
            allowed = top in ("hop", "yaml_edit") or top in sys.stdlib_module_names \
                or name.startswith("hopper.spec")
            self.assertTrue(allowed, f"{', '.join(sorted(files))} imports {name}")


class YardTests(unittest.TestCase):
    def test_hopper_yard_knows_hopper_by_its_spec(self):
        for name, files in imports("hopper_yard").items():
            if name.split(".")[0] == "hopper":
                self.assertTrue(name.startswith("hopper.spec"), f"{', '.join(sorted(files))} imports {name}")


if __name__ == "__main__":
    unittest.main()
