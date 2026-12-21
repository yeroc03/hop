"""drawing: how a stack's hoppers join, as data (graph) and as a diagram (mermaid)."""
import json
import unittest

from helpers import STACKS, stack_text

from hop.drawing import graph, mermaid, quoted
from hop.language import compile_hop
from hop.translate import read_stack

VALUES = {"PROCESSORS": "https://a.b/p", "POSTPROCESSORS": "https://a.b/q", "INBOX": "/volume2/inbox"}


def drawn(text):
    return graph(compile_hop(text, "x.hop").stack, VALUES)


class GraphTests(unittest.TestCase):
    def test_hoppers_and_the_links_between_them(self):
        found = graph(read_stack(stack_text("made/chain.yaml")), VALUES)
        self.assertEqual((found["graph"], found["stack"]), (1, "chain"))
        self.assertEqual(found["hoppers"][1], {
            "name": "encode", "runs": "ffmpeg", "input": "/volume2/movies/.hopperstack/chain/encode",
            "output": "/volume2/movies/.hopperstack/chain/movies", "unprocessed": "/volume2/movies/_unsorted"})
        self.assertEqual(found["links"], [
            {"from": "filter", "to": "encode", "kind": "output",
             "folder": "/volume2/movies/.hopperstack/chain/encode"},
            {"from": "encode", "to": "movies", "kind": "output",
             "folder": "/volume2/movies/.hopperstack/chain/movies"}])
        self.assertEqual(found["folders"][0], {"path": "/volume2/movies/_download", "watched_by": ["filter"],
                                               "filled_by": [], "set_aside_by": []})
        json.dumps(found)

    def test_a_splitter_s_links_say_which_files(self):
        found = graph(read_stack(stack_text("hop/pdf.yaml")), VALUES)
        self.assertEqual([(link["from"], link["to"], link["files"]) for link in found["links"]],
                         [("split", "convert", ["*.epub"]), ("split", "pdfs", ["*.pdf"])])

    def test_what_one_sets_aside_and_another_takes(self):
        found = graph(read_stack(stack_text("hop/tv-aside.yaml")), VALUES)
        self.assertEqual([(link["from"], link["to"], link["kind"]) for link in found["links"]],
                         [("tv", "anime", "unprocessed")])

    def test_variables_are_filled_in_where_they_can_be_and_never_needed(self):
        stack = read_stack(stack_text("hop/journal.yaml"))
        self.assertEqual(graph(stack, VALUES)["hoppers"][0]["input"], "/volume2/inbox/_download")
        self.assertIn("INBOX", graph(stack, {})["hoppers"][0]["input"])


class MermaidTests(unittest.TestCase):
    def lines(self, name):
        return mermaid(graph(read_stack(stack_text(name)), VALUES)).splitlines()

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

    def test_no_name_can_break_out_of_its_quotes(self):
        found = {"graph": 1, "stack": "s", "links": [], "hoppers": [
            {"name": "a", "runs": 'x"]; click', "input": "/v/x/<b>", "output": "/v/x/out", "unprocessed": "/v/x/no"}],
            "folders": [{"path": "/v/x/<b>", "watched_by": ["a"], "filled_by": [], "set_aside_by": []}]}
        text = mermaid(found)
        self.assertNotIn('x"]', text)
        self.assertNotIn("<b>", text)
        self.assertEqual([quoted(text) for text in ("*", "* *.x", "*.pdf", "1. x", "a # b")],
                         ['"#42;"', '"#42; *.x"', '"*.pdf"', '"#49;. x"', '"a #35; b"'])

    def test_two_folders_that_end_alike_are_told_apart(self):
        text = "\n".join(["stack s", "$a = /srv/one/x", "$b = /srv/two/x", "$ai = $a(in)", "$bi = $b(in)",
                          "#p = (@move)", "#q = (@move)", "$ai > #p", "$bi > #q"])
        lines = mermaid(drawn(text)).splitlines()
        self.assertTrue(any("/srv/one/x/in" in line for line in lines) and
                        any("/srv/two/x/in" in line for line in lines), lines)

    def test_every_stack_can_be_drawn(self):
        for path in sorted(STACKS.rglob("*.yaml")):
            with self.subTest(str(path.relative_to(STACKS))):
                self.assertTrue(mermaid(graph(read_stack(path.read_text()), {})).startswith("flowchart LR\n"))


if __name__ == "__main__":
    unittest.main()
