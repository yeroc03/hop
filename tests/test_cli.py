"""The hop command: one form in, another out."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import HOP, changed_lines

from hop.cli import main
from hop.compose import ComposeFile
from hop.formats import FORMATS, format_of, looks_like
from hop.language import looks_like_hop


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
                               ("a.graph", "graph"), ("a.mmd", "mermaid"), ("a.mermaid", "mermaid"),
                               ("A.HOP", "hop"), ("a.stack", "stack"), ("a.txt", None), ("compose", None)):
            self.assertEqual(format_of(name), expected, name)

    def test_what_s_piped_in_is_looked_at(self):
        for path in sorted(HOP.glob("*.hop")):
            self.assertEqual(looks_like(path.read_text()), "hop")
            self.assertEqual(looks_like(path.with_suffix(".yaml").read_text()), "compose")
            self.assertTrue(looks_like_hop(path.read_text()))
        self.assertEqual(looks_like('\n{"format": 1}'), "json")
        self.assertEqual(looks_like('{"format": 1, "variables": {}}'), "stack")


class ConvertingTests(Case):
    def test_hop_to_compose_is_the_file_beside_it(self):
        for path in sorted(self.folder.glob("*.hop")):
            with self.subTest(path.name):
                status, out, err = self.hop(path, "-t", "compose", "--web-ui")
                self.assertEqual((status, out), (0, path.with_suffix(".yaml").read_text()), err)

    def test_from_one_file_to_another(self):
        self.assertEqual(self.good(self.folder / "tv.hop", self.folder / "new.yaml", "--web-ui"), "")
        self.assertEqual((self.folder / "new.yaml").read_text(), (self.folder / "tv.yaml").read_text())

    def test_the_web_ui_is_there_when_it_s_asked_for(self):
        self.good(self.folder / "tv.hop", self.folder / "new.yaml")
        self.assertEqual(ComposeFile((self.folder / "new.yaml").read_text()).service_names(), ["tv", "anime"])

    def test_a_stack_needs_no_env_file_and_a_json_of_it_does(self):
        self.good(self.folder / "tv.hop", self.folder / "tv.stack")
        (self.folder / "stack.env").rename(self.folder / "values.env")
        status, _, err = self.hop(self.folder / "tv.stack", self.folder / "again.stack")
        self.assertEqual((status, err), (0, ""))
        self.assertIn("${PROCESSORS}/filebot.git", (self.folder / "tv.stack").read_text())
        self.assertIn("PROCESSORS have no value", self.hop(self.folder / "tv.stack", self.folder / "tv.json")[2])
        self.good(self.folder / "tv.stack", self.folder / "tv.json", "--env-file", self.folder / "values.env")
        self.assertEqual((self.folder / "tv.json").read_text(),
                         self.good(self.folder / "tv.hop", "-t", "json", "--env-file", self.folder / "values.env"))

    def test_a_stack_is_what_s_put_on_the_screen(self):
        self.good(self.folder / "tv.hop", self.folder / "tv.stack")
        for name in ("tv.hop", "tv.stack"):
            self.assertEqual(self.good(self.folder / name), (self.folder / "tv.stack").read_text())
        content = json.loads(self.good(self.folder / "tv.yaml", "-t", "json"))
        self.assertEqual((content["stack"], [hopper["name"] for hopper in content["hoppers"]]), ("tv", ["anime", "tv"]))
        self.assertEqual(content["hoppers"][0]["process"]["location"], "http://gitea.home.lan/hopper/filebot.git")

    def test_every_way_round_ends_in_the_same_stack(self):
        """.hop, compose, .stack, .graph and .json, each made from each other: every hopper does the same. How its
        container is started isn't what it does, and only a compose file says all of that."""
        def does(path):
            content = json.loads(self.good(path, "-t", "json"))
            return content["stack"], [{**hopper, "docker": None} for hopper in content["hoppers"]]
        for path in sorted(self.folder.glob("*.hop")):
            expected = does(path)
            for way in (("yaml",), ("json",), ("stack",), ("yaml", "hop"), ("json", "hop"), ("json", "yaml"), ("stack", "json"),
                        ("json", "yaml", "hop"), ("yaml", "json", "hop", "yaml"), ("yaml", "hop", "stack", "json", "stack"),
                        ("graph",), ("graph", "graph"), ("yaml", "graph", "yaml"), ("json", "graph", "hop"), ("hop", "graph", "stack", "graph", "json")):
                with self.subTest(path.name, way=way):
                    at = path
                    for number, extension in enumerate(way):
                        to = self.folder / f"{path.stem}{'-'.join(way)}{number}.{extension}"
                        self.good(at, to)
                        at = to
                    self.assertEqual(does(at), expected)

    def test_a_graph(self):
        """The same lines whatever it's made of. A .hop's and a .stack's hoppers keep their variables."""
        def lines(found):
            return sorted((edge["source"], edge["target"], edge.get("exit"), edge.get("files")) for edge in found["edges"])
        self.good(self.folder / "pdf.hop", self.folder / "pdf.stack")
        self.good(self.folder / "pdf.hop", self.folder / "pdf.json")
        self.good(self.folder / "pdf.stack", self.folder / "pdf.graph")
        found = json.loads((self.folder / "pdf.graph").read_text())
        self.assertIn(("#split", "/volume2/books/.hopperstack/pdf/pdfs", "output", ["*.pdf"]), lines(found))
        self.assertIn("${PROCESSORS}/pdf_printer.git", json.dumps(found["graph"]["hoppers"]))
        for name in ("pdf.hop", "pdf.json", "pdf.yaml"):
            self.assertEqual(lines(json.loads(self.good(self.folder / name, "-t", "graph"))), lines(found), name)

    def test_a_graph_is_the_stack_it_was_made_from(self):
        """Letter for letter, and without the env file that was beside it when it was made."""
        away = self.folder / "away"
        away.mkdir()
        for path in sorted(self.folder.glob("*.hop")):
            with self.subTest(path.name):
                self.good(path, away / "a.graph")
                self.good(path, away / "a.stack", "--force")
                self.assertEqual(self.good(away / "a.graph"), (away / "a.stack").read_text())
                self.assertEqual(self.good(away / "a.graph", "-t", "compose").split("\n", 1)[1],         # and its hoppers in their order
                                 self.good(path, "-t", "compose").split("\n", 1)[1])
                (away / "a.graph").unlink()

    def test_a_graph_that_was_edited(self):
        """What holds together is taken, and written into the compose file as any stack is. What doesn't is refused, and says why."""
        file = self.folder / "tv.graph"
        self.good(self.folder / "tv.yaml", file)
        text = file.read_text()
        file.write_text(text.replace("/_retry", "/_again"))
        before = (self.folder / "tv.yaml").read_text()
        self.good(file, self.folder / "tv.yaml", "--force")
        self.assertEqual((self.folder / "tv.yaml").read_text(), before.replace("/_retry", "/_again"))
        file.write_text(text.replace('"/volume2/tv/_retry"', '"/volume2/tv/_again"'))
        status, out, err = self.hop(file, "-t", "hop")
        self.assertEqual((status, out), (2, ""))
        self.assertEqual(err, f"hop: {file}: the folder /volume2/tv/_again is written as ${{TV}}/_retry, which is another\n")

    def test_a_graph_s_rules_go_by_the_env_file(self):
        rules = {"kind": "standard", "name": "move", "arguments": ["*.mkv", "${WHERE}/{name}"]}
        (self.folder / "w.stack").write_text(json.dumps({"format": 1, "stack": "w", "variables": {"WHERE": "tv"}, "hoppers": [
            {"name": "a", "input": "/volume2/x/_in", "output": "/volume2/x/split", "process": rules, "docker": {"env_file": "w.env"}},
            {"name": "b", "input": "/volume2/x/split/films", "output": "/volume2/x/out", "docker": {"env_file": "w.env"}}]}))
        (self.folder / "w.env").write_text("WHERE=films\n")
        self.good(self.folder / "w.stack", self.folder / "w.graph")
        self.assertEqual(self.good(self.folder / "w.graph"), self.good(self.folder / "w.stack"))
        (self.folder / "w.env").rename(self.folder / "elsewhere.env")
        status, _, err = self.hop(self.folder / "w.graph")
        self.assertEqual(status, 2)
        self.assertIn("(if an env file gives ${WHERE} another value, it's needed too)", err)
        self.good(self.folder / "w.graph", "--env-file", self.folder / "elsewhere.env")

    def test_a_diagram(self):
        self.good(self.folder / "pdf.yaml", self.folder / "pdf.mmd")
        self.assertTrue((self.folder / "pdf.mmd").read_text().startswith("flowchart LR\n"))
        self.good(self.folder / "pdf.hop", self.folder / "pdf.stack")
        self.assertEqual(self.good(self.folder / "pdf.stack", "-t", "mermaid").count("pdf_printer"), 1)

    def test_a_stack_s_problems_are_said_too(self):
        (self.folder / "two.stack").write_text(json.dumps({"format": 1, "stack": "two", "variables": {"R": "/volume2/r"}, "hoppers": [
            {"name": "a", "input": "${R}/in", "output": "${R}/a"}, {"name": "b", "input": "${R}/in", "output": "${R}/b"}]}))
        status, _, err = self.hop(self.folder / "two.stack", "-t", "json")
        self.assertEqual(status, 1)
        self.assertIn("two.stack: problem: a and b all watch /volume2/r/in", err)

    def test_piped(self):
        text = (self.folder / "tv.hop").read_text()
        out = self.good("-", stdin=text)
        self.assertEqual((json.loads(out)["stack"], "variables" in out), ("tv", True))
        self.assertIn("http://gitea.home.lan/hopper/filebot.git", self.good("-", "-t", "json", "--env-file", self.folder / "stack.env", stdin=text))
        again = self.good("-", "-t", "hop", stdin=out)
        self.assertTrue(looks_like_hop(again))

    def test_the_same_form_is_that_form_tidied_and_a_compose_file_untouched(self):
        self.assertEqual(self.good(self.folder / "tv.yaml", "-t", "compose"), (self.folder / "tv.yaml").read_text())
        short = '{"format": 1, "stack": "s", "hoppers": [{"name": "a", "input": "/v/x/in"}]}'
        once = self.good("-", "-t", "json", stdin=short)
        self.assertEqual(json.loads(once)["hoppers"][0]["output"], "/v/x/processed")
        self.assertEqual(self.good("-", "-t", "json", stdin=once), once)
        self.assertEqual(json.loads(self.good("-", stdin=short)), {**json.loads(short)})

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
        for name, how in (("tv.yaml", "--force writes into it, only what's different"), ("tv.hop", "--force writes over it")):
            status, _, err = self.hop(self.folder / "pdf.hop", self.folder / name)
            self.assertEqual(status, 2)
            self.assertIn(f"{name} is there already: {how}", err)
        self.assertEqual((self.folder / "tv.yaml").read_text(), before)

    def test_forced_a_compose_file_is_written_into(self):
        """Its comments, its web UI and what hop has no word for stay."""
        file = self.folder / "tv.yaml"
        before = "# mine\n" + file.read_text().replace("    init: true\n", "    init: true\n    mem_limit: 1g\n")
        file.write_text(before)
        self.good(self.folder / "tv.hop", file, "--force")
        self.assertEqual(file.read_text(), before)
        (self.folder / "tv.hop").write_text((self.folder / "tv.hop").read_text().replace("AniDB", "TheTVDB"))
        self.good(self.folder / "tv.hop", file, "--force")
        self.assertEqual(changed_lines(before, file.read_text())[0], [line for line in before.splitlines() if "AniDB" in line])

    def test_forced_a_hop_keeps_its_names(self):
        file = self.folder / "tv.hop"
        before = file.read_text()
        self.good(self.folder / "tv.yaml", file, "--force")
        self.assertEqual(file.read_text(), before)
        self.good(file, self.folder / "x.stack")
        changed = json.loads((self.folder / "x.stack").read_text())
        changed["hoppers"][0]["preprocess"] = {"max_files": 9}
        (self.folder / "x.stack").write_text(json.dumps(changed))
        self.good(self.folder / "x.stack", file, "--force")
        self.assertIn("$input > #tv > $output 2> $retry\n", file.read_text())
        self.assertIn("--max-files 9", file.read_text())

    def test_errors_say_where_and_write_nothing(self):
        (self.folder / "bad.hop").write_text("stack bad\n$in > #nope\n")
        status, out, err = self.hop(self.folder / "bad.hop", self.folder / "bad.yaml")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("bad.hop:2:7: error: #nope is never declared", err)
        self.assertFalse((self.folder / "bad.yaml").exists())

    def test_a_stack_with_problems_is_written_and_said(self):
        (self.folder / "two.hop").write_text("stack two\n$r = /volume2/r\n$in = $r(_in)\n"
                                             "#a = (@move)\n#b = (@move)\n$in > #a\n$in > #b\n")
        status, _, err = self.hop(self.folder / "two.hop", self.folder / "two.yaml")
        self.assertEqual(status, 1)
        self.assertIn("two.hop:6: problem: a and b all watch $in", err)
        status, out, err = self.hop(self.folder / "two.yaml")
        self.assertEqual((status, json.loads(out)["stack"]), (1, "two"))
        self.assertIn("two.yaml: problem: a and b all watch /volume2/r/_in", err)

    def test_what_can_t_be_read_or_written(self):
        (self.folder / "a.txt").write_text("name: x\n")
        (self.folder / "odd.json").write_text('{"format": 1, "stack": "s", "hoppers": [{"nmae": "a"}]}')
        (self.folder / "odd.graph").write_text('{"graph": {"stack": "s", "hoppers": []}, "nodes": 1}')
        shutil.copy(self.folder / "odd.graph", self.folder / "g.json")
        (self.folder / "broken.yaml").write_text("a: [")
        self.good(self.folder / "pdf.hop", self.folder / "pdf.mmd")
        self.good(self.folder / "tv.hop", self.folder / "tv.stack")
        for arguments, said in (
                ((self.folder / "none.hop",), "none.hop: No such file"),
                ((self.folder / "tv.hop", self.folder / "x.txt"), "x.txt: can't tell the format from its name (.stack, .hop, .yaml, .json, .graph, .mmd)"),
                ((self.folder / "odd.json",), "odd.json: hopper 1: 'nmae' isn't something it has (did you mean name?)"),
                ((self.folder / "odd.graph",), "odd.graph: nodes is a list of objects, each with its id and kind"),
                ((self.folder / "g.json",), "g.json: nodes is a list of objects"),              # a .graph, whatever it's called
                ((self.folder / "pdf.mmd", "-t", "json"), "pdf.mmd: a diagram is only written"),
                ((self.folder / "broken.yaml",), "broken.yaml: not YAML that compose could read"),
                ((self.folder / "tv.hop", "-t", "toml"), "invalid choice"),
                ((self.folder / "tv.hop", self.folder / "x.yaml", "-t", "hop"), "x.yaml says by its name what it is"),
                ((self.folder, ), "Is a folder"),
                ((self.folder / "tv.hop", "--env-file", self.folder / "no.env"), "no.env: No such file"),
                (("-",), "-: there's nothing in it")):
            with self.subTest(said):
                status, out, err = self.hop(*arguments)
                self.assertEqual((status, out), (2, ""), err)
                self.assertIn(said, err)

    def test_a_variable_without_a_value_is_named(self):
        self.good(self.folder / "tv.hop", self.folder / "tv.stack")
        (self.folder / "stack.env").unlink()
        status, _, err = self.hop(self.folder / "tv.yaml", "-t", "json")
        self.assertEqual(status, 2)
        self.assertIn("POSTPROCESSORS and PROCESSORS have no value", err)
        for form in ("mermaid", "graph", "stack", "hop"):
            self.assertEqual(self.hop(self.folder / "tv.yaml", "-t", form)[0], 0)       # these can do without
        status, _, err = self.hop(self.folder / "tv.stack", self.folder / "new.yaml")
        self.assertEqual(status, 0)
        self.assertIn("tv.stack: warning: stack.env isn't there yet", err)
        self.assertIn("tv.stack: warning: PROCESSORS has no value: stack.env has to give it one before deploying", err)

    def test_in_a_hop_a_variable_without_a_value_is_an_error_at_its_line(self):
        """Nothing is written, in any form."""
        (self.folder / "stack.env").unlink()
        for form in ("yaml", "stack", "json"):
            status, _, err = self.hop(self.folder / "tv.hop", self.folder / f"new.{form}")
            self.assertEqual(status, 2)
            self.assertRegex(err, r"tv\.hop:\d+:\d+: error: <PROCESSORS> has no value: it isn't in stack\.env \(stack\.env isn't there\)")
            self.assertFalse((self.folder / f"new.{form}").exists())
        self.good("-", stdin=(self.folder / "tv.hop").read_text())          # down a pipe there's nowhere to look

    def test_what_a_stack_can_t_say_is_refused_and_the_file_is_fine(self):
        file = self.folder / "tv.yaml"
        file.write_text(file.read_text().replace("    environment:\n", "    environment:\n      HOPPER_STALLED_MINUTES: ${M}\n", 1))
        for form in ("stack", "hop", "json", "graph"):
            status, out, err = self.hop(file, "-t", form)
            self.assertEqual((status, out), (2, ""))
            self.assertIn("HOPPER_STALLED_MINUTES is a variable, in minutes, and a .stack counts seconds", err)
        status, out, err = self.hop(file, "-t", "mermaid")
        self.assertEqual((status, out[:9]), (1, "flowchart"))
        self.assertIn("tv.yaml: error: tv: HOPPER_STALLED_MINUTES is a variable", err)

    def test_no_value_from_an_env_file_is_ever_said(self):
        with open(self.folder / "stack.env", "a") as fh:
            fh.write("APPRISE_URLS=gotify://h/hush-hush\nLICENSE=hush-hush\nHOPPER_GIT_TOKEN=hush-hush\n")
        for form in FORMATS:
            status, out, err = self.hop(self.folder / "media.hop", "-t", form)
            self.assertEqual(status, 0, err)
            self.assertNotIn("hush-hush", out + err, form)


if __name__ == "__main__":
    unittest.main()
