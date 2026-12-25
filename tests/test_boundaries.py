"""What hop stands on: hopper's spec, yaml-edit and Python's own library. Never the rest of
hopper, and nothing of the programs that use hop."""
import ast
import sys
import unittest
from dataclasses import fields

import helpers

from hop.stack import Stack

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

    def test_the_compiler_doesn_t_know_of_compose_files(self):
        """The stages up to the .stack: nothing of how a compose file is laid out, read or written."""
        for name, files in imports("hop").items():
            if name.split(".")[1:2] and name.split(".")[1] in ("yaml", "templates", "mounts", "merge", "moves", "formats"):
                for stage in ("tokens", "parse", "names", "facts", "preprocessor", "design"):
                    self.assertNotIn(f"hop/language/{stage}.py", files, name)

    def test_a_stack_says_nothing_of_what_a_hopper_is(self):
        """It's hopper's to say. A field for an input here would be a second model of a hopper."""
        self.assertEqual([field.name for field in fields(Stack)], ["design", "env"])


if __name__ == "__main__":
    unittest.main()
