"""The documentation says what's so: its examples compile, its tables match the code."""
import json
import re
import unittest
from pathlib import Path

from helpers import TESTS

from hop.drawing import mermaid
from hop.formats import FORMATS, READ
from hop.language import compile_hop, design_hop
from hop.language.names import BUILT_IN_PROCESSORS
from hopper.spec import contract, graph, settings

ROOT = TESTS.parent
PAGES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


def blocks(page: Path, language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```", page.read_text(), re.MULTILINE | re.DOTALL)


def table(page: str, heading: str) -> list[list[str]]:
    """The cells of the first table under a heading, without its first two rows."""
    text = (ROOT / page).read_text().split(f"\n## {heading}\n", 1)[1]
    rows = re.search(r"(?:^\|.*\n)+", text, re.MULTILINE).group().splitlines()[2:]
    return [[cell.strip() for cell in re.split(r"(?<!\\)\|", row)[1:-1]] for row in rows]


class ExampleTests(unittest.TestCase):
    def test_every_example_compiles_and_has_nothing_wrong(self):
        found = [(page.name, text) for page in PAGES for text in blocks(page, "hop")]
        self.assertGreaterEqual(len(found), 4)
        for name, text in found:
            with self.subTest(name, first=text.splitlines()[0]):
                self.assertEqual(compile_hop(text, "example.hop").mistakes, [])

    def test_the_readme_s_diagram_is_its_example_s(self):
        readme = ROOT / "README.md"
        self.assertEqual(mermaid(graph.to_graph(design_hop(blocks(readme, "hop")[0]).design)), blocks(readme, "mermaid")[0])

    def test_the_graph_shown_is_the_readme_s_example_s(self):
        """Not all of it: each line that's shown is there."""
        made = graph.write(graph.to_graph(design_hop(blocks(ROOT / "README.md", "hop")[0]).design))
        shown = next(text for text in blocks(ROOT / "docs" / "formats.md", "json") if '"graph"' in text)
        self.assertEqual(json.loads(shown)["graph"]["stack"], json.loads(made)["graph"]["stack"])
        for line in shown.splitlines():
            self.assertIn(line.rstrip(","), [one.rstrip(",") for one in made.splitlines()])


class TableTests(unittest.TestCase):
    def test_the_preprocessor_s_options(self):
        said = [(re.match(r"`(--\S+)", cells[0]).group(1), cells[1].strip("`"))
                for cells in table("docs/language.md", "The preprocessor")]
        self.assertEqual(said, [(s.option, s.variable) for s in settings.of(settings.PREPROCESS)])

    def test_hopper_s_own_processors_and_steps(self):
        text = (ROOT / "docs" / "language.md").read_text()
        said = [name for name in re.findall(r"^\| `([@+]\w+)` \|", text, re.MULTILINE) if name[1:] != "name"]
        self.assertEqual(said, [f"@{name}" for name in BUILT_IN_PROCESSORS]
                         + [f"+{name}" for name in (*contract.BUILT_IN_STEPS, *contract.LIBRARY_STEPS)])

    def test_the_forms(self):
        rows = {cells[0].strip("`"): cells for cells in table("README.md", "Using it")}
        self.assertEqual({name: tuple(re.findall(r"`(\.[\w.]+)`", cells[1])) for name, cells in rows.items()}, FORMATS)
        self.assertEqual(tuple(name for name, cells in rows.items() if cells[2] == "yes"), READ)
        self.assertEqual(list(rows), list(FORMATS))


class LinkTests(unittest.TestCase):
    def test_links_within_the_repository_lead_somewhere(self):
        for page in PAGES:
            text = page.read_text()
            for target in re.findall(r"\]\((?!https?:)([^)]+)\)", text):
                path, _, anchor = target.partition("#")
                other = (page.parent / path) if path else page
                self.assertTrue(other.is_file(), f"{page.name}: {target}")
                if anchor:
                    headings = re.findall(r"^#+ (.+)$", other.read_text(), re.MULTILINE)
                    slugs = [re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings]
                    self.assertIn(anchor, slugs, page.name)


if __name__ == "__main__":
    unittest.main()
