"""The hop command: one form in, another out."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import STACKS

from hop.cli import main
from hop.compose import ComposeFile
from hop.formats import FORMATS, format_of, looks_like
from hop.language import looks_like_hop

HOP = STACKS / "hop"


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for path in HOP.iterdir():
            shutil.copy(path, self.folder)

    def hop(self, *arguments, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin)):
            try:
                status = main([str(argument) for argument in arguments])
            except SystemExit as error:                 # argparse's
                status = error.code
        return status, out.getvalue(), err.getvalue()

    def good(self, *arguments, **more):
        status, out, err = self.hop(*arguments, **more)
        self.assertEqual(status, 0, err)
        return out


class FormatTests(Case):
    def test_the_extension_says_which(self):
        for name, expected in (("a.hop", "hop"), ("a.yaml", "compose"), ("a.yml", "compose"), ("a.json", "json"),
                               ("a.graph.json", "graph"), ("a.mmd", "mermaid"), ("a.mermaid", "mermaid"),
                               ("A.HOP", "hop"), ("a.txt", None), ("compose", None)):
            self.assertEqual(format_of(name), expected, name)

    def test_what_s_piped_in_is_looked_at(self):
        for path in sorted(HOP.glob("*.hop")):
            self.assertEqual(looks_like(path.read_text()), "hop")
            self.assertEqual(looks_like(path.with_suffix(".yaml").read_text()), "compose")
            self.assertTrue(looks_like_hop(path.read_text()))
        self.assertEqual(looks_like('\n{"format": 1}'), "json")


class ConvertingTests(Case):
    def test_hop_to_compose_is_the_file_beside_it(self):
        for path in sorted(self.folder.glob("*.hop")):
            with self.subTest(path.name):
                status, out, err = self.hop(path, "-t", "compose")
                self.assertEqual((status, out), (0, path.with_suffix(".yaml").read_text()), err)

    def test_to_a_file(self):
        out = self.good(self.folder / "tv.hop", "-o", self.folder / "new.yaml")
        self.assertEqual(out, "")
        self.assertEqual((self.folder / "new.yaml").read_text(), (self.folder / "tv.yaml").read_text())

    def test_json_is_what_it_says_when_nobody_asks(self):
        content = json.loads(self.good(self.folder / "tv.hop"))
        self.assertEqual((content["stack"], [hopper["name"] for hopper in content["hoppers"]]), ("tv", ["anime", "tv"]))
        self.assertEqual(content["hoppers"][0]["process"]["location"], "http://gitea.home.lan/hopper/filebot.git")

    def test_every_way_round_ends_in_the_same_stack(self):
        """.hop, compose and JSON, each made from each other: the JSON of all of them is one."""
        for path in sorted(self.folder.glob("*.hop")):
            expected = self.good(path)
            for way in (("yaml",), ("json",), ("yaml", "hop"), ("json", "hop"), ("json", "yaml"),
                        ("json", "yaml", "hop"), ("yaml", "json", "hop", "yaml")):
                with self.subTest(path.name, way=way):
                    at = path
                    for number, extension in enumerate(way):
                        to = self.folder / f"way{number}.{extension}"
                        self.good(at, "-o", to, "--force")
                        at = to
                    self.assertEqual(self.good(at), expected)

    def test_a_graph_and_a_diagram(self):
        found = json.loads(self.good(self.folder / "pdf.hop", "-t", "graph"))
        self.assertEqual([link["to"] for link in found["links"]], ["convert", "pdfs"])
        self.good(self.folder / "pdf.yaml", "-o", self.folder / "pdf.mmd")
        self.assertTrue((self.folder / "pdf.mmd").read_text().startswith("flowchart LR\n"))
        self.good(self.folder / "pdf.hop", "-o", self.folder / "pdf.json")
        self.assertEqual(json.loads(self.good(self.folder / "pdf.json", "-t", "graph")), {
            **found, "hoppers": sorted(found["hoppers"], key=lambda hopper: hopper["name"]),
            "folders": mock.ANY})

    def test_piped(self):
        text = (self.folder / "tv.hop").read_text()
        out = self.good("-", "--env-file", self.folder / "stack.env", stdin=text)
        self.assertEqual(json.loads(out)["stack"], "tv")
        again = self.good("-", "-t", "hop", stdin=out)
        self.assertTrue(looks_like_hop(again))

    def test_the_same_form_is_that_form_tidied_and_a_compose_file_untouched(self):
        self.assertEqual(self.good(self.folder / "tv.yaml", "-t", "compose"), (self.folder / "tv.yaml").read_text())
        short = '{"format": 1, "stack": "s", "hoppers": [{"name": "a", "input": "/v/x/in"}]}'
        once = self.good("-", stdin=short)
        self.assertEqual(json.loads(once)["hoppers"][0]["output"], "/v/x/processed")
        self.assertEqual(self.good("-", stdin=once), once)

    def test_how_new_services_are_set_up(self):
        text = self.good(self.folder / "journal.hop", "-t", "compose", "--registry", "gitea.home.lan/hopper/",
                         "--hoppers", "/srv/hoppers", "--web-port", "8390")
        compose = ComposeFile(text)
        self.assertEqual(compose.service("copy")["image"], "gitea.home.lan/hopper/hopper:latest")
        self.assertIn(("/srv/hoppers/journal/copy/data", "/data"), compose.volumes("copy"))
        self.assertEqual(compose.service("web-ui")["ports"], ["8390:8380"])


class RefusingTests(Case):
    def test_a_file_that_s_there_stays(self):
        before = (self.folder / "tv.yaml").read_text()
        status, _, err = self.hop(self.folder / "pdf.hop", "-o", self.folder / "tv.yaml")
        self.assertEqual(status, 2)
        self.assertIn("tv.yaml is there already", err)
        self.assertEqual((self.folder / "tv.yaml").read_text(), before)
        self.good(self.folder / "pdf.hop", "-o", self.folder / "tv.yaml", "--force")
        self.assertEqual((self.folder / "tv.yaml").read_text().splitlines()[1], "name: pdf")

    def test_errors_say_where_and_write_nothing(self):
        (self.folder / "bad.hop").write_text("stack bad\n$in > #nope\n")
        status, out, err = self.hop(self.folder / "bad.hop", "-o", self.folder / "bad.yaml")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("bad.hop:2:7: error: #nope is never declared", err)
        self.assertFalse((self.folder / "bad.yaml").exists())

    def test_a_stack_with_problems_is_written_and_said(self):
        (self.folder / "two.hop").write_text("stack two\n$r = /volume2/r\n$in = $r(_in)\n"
                                             "#a = (@move)\n#b = (@move)\n$in > #a\n$in > #b\n")
        status, _, err = self.hop(self.folder / "two.hop", "-o", self.folder / "two.yaml")
        self.assertEqual(status, 1)
        self.assertIn("two.hop:6: problem: a and b all watch $in", err)
        status, out, err = self.hop(self.folder / "two.yaml")
        self.assertEqual((status, json.loads(out)["stack"]), (1, "two"))
        self.assertIn("two.yaml: problem: a and b all watch /volume2/r/_in", err)

    def test_what_can_t_be_read_or_written(self):
        (self.folder / "a.txt").write_text("name: x\n")
        (self.folder / "odd.json").write_text('{"format": 1, "stack": "s", "hoppers": [{"nmae": "a"}]}')
        (self.folder / "g.json").write_text(self.good(self.folder / "tv.hop", "-t", "graph"))
        (self.folder / "broken.yaml").write_text("a: [")
        for arguments, said in (
                ((self.folder / "none.hop",), "none.hop: No such file"),
                ((self.folder / "tv.hop", "-o", self.folder / "x.txt"), "x.txt: can't tell the format"),
                ((self.folder / "odd.json",), "odd.json: hopper 1: 'nmae' isn't something it has (did you mean name?)"),
                ((self.folder / "g.json",), "g.json: it's a graph, which only says how the hoppers join"),
                ((self.folder / "broken.yaml",), "broken.yaml: not YAML that compose could read"),
                ((self.folder / "tv.hop", "-f", "graph"), "invalid choice"),
                ((self.folder / "tv.hop", "--env-file", self.folder / "no.env"), "no.env: No such file"),
                (("-",), "-: there's nothing in it")):
            with self.subTest(said):
                status, out, err = self.hop(*arguments)
                self.assertEqual((status, out), (2, ""), err)
                self.assertIn(said, err)

    def test_a_variable_without_a_value_is_named(self):
        (self.folder / "stack.env").unlink()
        status, _, err = self.hop(self.folder / "tv.yaml")
        self.assertEqual(status, 2)
        self.assertIn("tv.yaml: tv: HOPPER_PROCESS needs PROCESSORS, and no env file gives it a value", err)
        self.assertEqual(self.hop(self.folder / "tv.yaml", "-t", "mermaid")[0], 0)      # a drawing can do without

    def test_no_value_from_an_env_file_is_ever_said(self):
        with open(self.folder / "stack.env", "a") as fh:
            fh.write("APPRISE_URLS=gotify://h/hush-hush\nLICENSE=hush-hush\nHOPPER_GIT_TOKEN=hush-hush\n")
        for form in FORMATS:
            status, out, err = self.hop(self.folder / "media.hop", "-t", form)
            self.assertEqual(status, 0, err)
            self.assertNotIn("hush-hush", out + err, form)


if __name__ == "__main__":
    unittest.main()
