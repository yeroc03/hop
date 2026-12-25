"""drawing: a stack as a diagram, by walking its graph."""
import re
import unittest

from helpers import HOP, STACKS, stack_files, stack_text

from hop import yaml
from hop.drawing import mermaid, quoted
from hop.language import compile_hop
from hopper.spec.design import Design
from hopper.spec.graph import to_graph


def drawn(file: str, values: dict[str, str]) -> str:
    """A compose file as a diagram."""
    return mermaid(to_graph(yaml.read(file).design, values))


VALUES = {"PROCESSORS": "https://a.b/p", "POSTPROCESSORS": "https://a.b/q", "INBOX": "/volume2/inbox"}


class MermaidTests(unittest.TestCase):
    def lines(self, name):
        return drawn(stack_text(name), VALUES).splitlines()

    def test_a_chain(self):
        lines = self.lines("made/chain.yaml")
        self.assertEqual(lines[0], "flowchart LR")
        self.assertIn('  h1[\\"filter<br>move"/]', lines)
        self.assertIn('  f1[("movies/_download")]', lines)
        self.assertIn("  f1 --> h1", lines)
        self.assertIn("  h1 --> h2", lines)                 # the folder between them has no name to show
        self.assertFalse([line for line in lines if "hopperstack" in line])

    def test_files_set_aside_are_dotted(self):
        lines = self.lines("hop/tv-aside.yaml")
        self.assertIn("  h1 -.-> h2", lines)
        self.assertEqual(len([line for line in lines if "unsorted" in line]), 1)

    def test_a_splitter_s_lines_say_which_files(self):
        self.assertIn('  h1 -- "*.pdf" --> h3', self.lines("hop/pdf.yaml"))

    def test_a_folder_joined_to_nothing_is_drawn(self):
        found = to_graph(Design("s", ({"name": "a", "input": "/v/x/in"},), {}, ("/v/x/later",)))
        self.assertIn('[("x/later")]', mermaid(found))

    def test_no_name_can_break_out_of_its_quotes(self):
        text = mermaid(to_graph(Design("s", ({"name": "a", "input": "/v/x/<b>", "process": {"kind": "path", "location": '/x"]; click'}},))))
        self.assertNotIn('x"]', text)
        self.assertNotIn("<b>", text)
        self.assertEqual([quoted(text) for text in ("*", "* *.x", "*.pdf", "1. x", "a # b")],
                         ['"#42;"', '"#42; *.x"', '"*.pdf"', '"#49;. x"', '"a #35; b"'])

    def test_two_folders_that_end_alike_are_told_apart(self):
        text = "\n".join(["stack s", "$a = /srv/one/x", "$b = /srv/two/x", "$ai = $a(in)", "$bi = $b(in)",
                          "#p = (@move)", "#q = (@move)", "$ai > #p", "$bi > #q"])
        lines = mermaid(to_graph(compile_hop(text).design)).splitlines()
        self.assertTrue(any("/srv/one/x/in" in line for line in lines) and
                        any("/srv/two/x/in" in line for line in lines), lines)

    def test_the_same_drawing_from_a_hop_and_from_its_compose_file(self):
        def joined(text):           # what's joined to what, whatever each is called in the diagram
            names = dict(re.findall(r"^  (\w+)[\[(\\]+(.*?)[\])/]+$", text, re.MULTILINE))
            return sorted((names[a], line, names[b]) for a, line, b in re.findall(r"^  (\w+) (-.*->) (\w+)$", text, re.MULTILINE))
        for path in sorted(HOP.glob("*.hop")):
            with self.subTest(path.name):
                self.assertEqual(joined(mermaid(to_graph(compile_hop(path.read_text()).design, VALUES))),
                                 joined(drawn(path.with_suffix(".yaml").read_text(), VALUES)))

    def test_every_compose_file_can_be_drawn(self):
        """Also one with no name, or with variables nobody gives a value."""
        for path in stack_files():
            with self.subTest(str(path.relative_to(STACKS))):
                self.assertTrue(drawn(path.read_text(), {}).startswith("flowchart LR\n"))


if __name__ == "__main__":
    unittest.main()
