"""A .hop to a .stack: the compiler's last stage, straight from the facts, and hop's Stack object."""
import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import STACKS

from hop.compose import ComposeFile
from hop.env import Env
from hop.exchange import from_compose
from hop.language import HopError, compile_hop
from hop.language.printer import print_hop
from hop.stack import Stack
from hop.translate import read_stack
from hopper.spec import design, resolved
from hopper.spec.contract import ContractError

HOP = STACKS / "hop"
HEAD = """\
stack s
$root = /volume2/x
$in   = $root(_in)
$out  = $root(out)
"""

PDF = """{
  "format": 1,
  "stack": "pdf",
  "variables": {
    "BOOKS": "/volume2/books",
    "PROCESSORS": null
  },
  "hoppers": [
    {
      "name": "convert",
      "input": "${BOOKS}/.hopperstack/pdf/convert",
      "output": "${BOOKS}/converted",
      "unprocessed": "${BOOKS}/_unsorted",
      "process": {
        "kind": "git",
        "location": "${PROCESSORS}/pdf_printer.git"
      },
      "postprocess": [
        {
          "kind": "standard",
          "name": "delete"
        }
      ],
      "docker": {
        "env_file": "stack.env"
      }
    },
    {
      "name": "pdfs",
      "input": "${BOOKS}/.hopperstack/pdf/pdfs",
      "output": "${BOOKS}/converted",
      "unprocessed": "${BOOKS}/_unsorted",
      "process": {
        "kind": "standard",
        "name": "move"
      },
      "postprocess": [
        {
          "kind": "standard",
          "name": "delete"
        }
      ],
      "docker": {
        "env_file": "stack.env"
      }
    },
    {
      "name": "split",
      "input": "${BOOKS}/_download",
      "output": "${BOOKS}/.hopperstack/pdf",
      "unprocessed": "${BOOKS}/_unsorted",
      "process": {
        "kind": "standard",
        "name": "move",
        "arguments": ["*.pdf", "pdfs/{parent}/{name}", "*.epub", "convert/{parent}/{name}"]
      },
      "postprocess": [
        {
          "kind": "standard",
          "name": "cleanup"
        }
      ],
      "docker": {
        "env_file": "stack.env"
      }
    }
  ]
}
"""


def designed(text: str) -> design.Design:
    return compile_hop(text, "test.hop").design


def items(text: str) -> dict[str, dict]:
    return {hopper["name"]: hopper for hopper in designed(text).hoppers}


def without_docker(stack: resolved.Resolved) -> dict[str, str]:
    """What each hopper does, and nothing of how its container is started."""
    return {hopper.name: resolved.digest(resolved.item(hopper)) for hopper in stack.hoppers}


class DesignTests(unittest.TestCase):
    def test_the_whole_of_one(self):
        self.assertEqual(design.write(designed((HOP / "pdf.hop").read_text())), PDF)

    def test_every_example_does_what_its_compose_file_does(self):
        """The .stack, resolved, is the JSON read from the YAML beside the example."""
        env = Env.of_file(HOP / "stack.env")
        for path in sorted(HOP.glob("*.hop")):
            with self.subTest(path.name):
                expected, _ = from_compose(ComposeFile(path.with_suffix(".yaml").read_text()), env)
                found = resolved.read(Stack(designed(path.read_text()), env).to_json())
                self.assertEqual((found.name, without_docker(found)), (expected.name, without_docker(expected)))

    def test_only_what_the_hop_says_is_there(self):
        self.assertEqual(items(HEAD + "#a = (@move)\n$in > #a\n"),
                         {"a": {"name": "a", "input": "/volume2/x/_in", "process": {"kind": "standard", "name": "move"}}})

    def test_the_order_of_the_declarations_changes_nothing(self):
        """#c is fed by #b, and #b by #a, so both set aside where #a does, whichever is declared first."""
        found = set()
        for names in itertools.permutations("abc"):
            text = HEAD + "$bad = $root(bad)\n" + "".join(f"#{name} = (@move)\n" for name in names) \
                + "$in > #a 2> $bad\n#a | #b | #c > $out\n"
            found.add(design.write(designed(text)))
            compose = ComposeFile(compile_hop(text, "test.hop").text)
            self.assertEqual({compose.environment(name)["HOPPER_UNPROCESSED"] for name in "abc"}, {"/volume2/x/bad"})
        self.assertEqual(len(found), 1)

    def test_where_a_fed_hopper_sets_aside(self):
        """Where its feeder does, though that's hopper's default there and not here; but not into the
        folder of the hopper that takes its feeder's leftovers."""
        deep = HEAD + "$deep = $root(a/_in)\n#a = (@move)\n#b = (@move)\n$deep > #a | #b > $out\n"
        self.assertEqual(items(deep)["b"]["unprocessed"], "/volume2/x/a/_unprocessed")
        aside = HEAD + "$bad = $root(bad)\n#a = (@move)\n#b = (@move)\n#c = (@move)\n$in > #a | #b > $out\n#a 2| #c > $out 2> $bad\n"
        self.assertNotIn("unprocessed", items(aside)["b"])
        self.assertEqual(items(aside)["a"]["unprocessed"], "/volume2/x/.hopperstack/s/c")

    def test_its_settings_have_their_places(self):
        found = items(HEAD + '#a = (^base(--stalled 2h --temp-patterns "*.b *.a") @move +notify HOPPER_MAX_ATTEMPTS=3 '
                             'HOPPER_POSTPROCESS_TIMEOUT_SECONDS=9 KEY=5)\n$in > #a\n')["a"]
        self.assertEqual(found["preprocess"], {"stalled_seconds": 7200, "temp_patterns": ["*.b", "*.a"]})
        self.assertEqual(found["process"]["max_attempts"], 3)
        self.assertEqual(found["postprocess"], [{"kind": "standard", "name": "notify", "timeout_seconds": 9}])
        self.assertEqual(found["environment"], {"KEY": "5"})

    def test_where_code_is_from(self):
        found = items("stack s\n<HERE> = /volume2/x\n$in = <HERE>\n@one = https://x.org/me/one.git@v1\n@two = /dev/two\n@three = three:v3\n"
                      "+print = /dev/print\n#a = (@one(-x) +print)\n#b = (@two)\n#c = (@three)\n#d = (@all)\n"
                      "$in > #a\n$in > #b\n$in > #c\n$in > #d\n")
        self.assertEqual(found["a"]["process"], {"kind": "git", "location": "https://x.org/me/one.git@v1", "arguments": ["-x"]})
        self.assertEqual(found["a"]["postprocess"], [{"kind": "path", "location": "/dev/print"}])
        self.assertEqual(found["b"]["process"], {"kind": "path", "location": "/dev/two"})
        self.assertEqual(found["c"]["process"], {"kind": "git", "location": "${PROCESSORS}/three.git@v3"})
        self.assertEqual(found["d"]["process"], {"kind": "standard", "name": "all"})

    def test_a_name_that_s_declared_is_a_variable_and_any_other_dollar_is_text(self):
        text = "stack s\n<HERE> = /volume2/x\n<THERE>\n$in = <HERE>\n@mine = /dev/mine\n" \
               "#a = (@mine(${HERE}/fonts $B ${file%.*} ${OTHER} $$))\n$in > #a\n"
        done = compile_hop(text, "test.hop")
        self.assertEqual(done.design.variables, {"HERE": "/volume2/x", "THERE": None})
        self.assertEqual(done.design.hoppers[0]["process"]["arguments"], ["${HERE}/fonts", "$B", "${file%.*}", "${OTHER}", "$$"])
        self.assertIn("${HERE:-/volume2/x}/fonts $$B $${file%.*} $${OTHER} $$$$", done.text)

    def test_a_dollar_in_a_folder(self):
        """Doubled in the .hop, as compose has it: one dollar in the folder's name."""
        self.assertEqual(items("stack s\n$in = /volume2/a$$b\n#a = (@move)\n$in > #a\n")["a"]["input"], "/volume2/a$b")

    def test_a_default_with_braces_in_it(self):
        done = compile_hop("stack s\n<HERE> = /volume2/{x}\n$in = <HERE>\n#a = (@move)\n$in > #a\n", "test.hop")
        self.assertEqual((done.design.variables, done.design.hoppers[0]["input"]), ({"HERE": "/volume2/{x}"}, "${HERE}"))
        self.assertIn("HOPPER_INPUT: ${HERE:-/volume2/{x}}\n", done.text)

    def test_a_variable_in_an_address(self):
        done = compile_hop("stack s\n$in = /volume2/x\n@mine = https://${HOST}/me/mine.git@v1\n#a = (@mine)\n$in > #a\n", "test.hop")
        self.assertEqual((done.design.variables, done.design.hoppers[0]["process"]["location"]),
                         ({"HOST": None}, "https://${HOST}/me/mine.git@v1"))
        self.assertIn("HOPPER_PROCESS: https://${HOST}/me/mine.git@v1", done.text)

    def test_a_hopper_nobody_gave_an_input(self):
        done = compile_hop(HEAD + "#a = (@move)\n#a > $out\n", "test.hop")
        self.assertNotIn("input", done.design.hoppers[0])
        self.assertTrue(done.problems)

    def test_a_folder_no_hopper_uses(self):
        found = designed(HEAD + "$later = $root(later)\n$deeper = $later(x)\n#a = (@move)\n$in > #a\n")
        self.assertEqual(found.unattached_folders, ("/volume2/x/out", "/volume2/x/later/x"))      # not what others are inside

    def test_what_hopper_wouldn_t_take_is_an_error_at_the_hopper(self):
        for parts, why in (("@move +notify HOPPER_MAX_FILES=x", "#a: HOPPER_MAX_FILES must be a whole number, not 'x'"),
                           ("@move HOPPER_QUIET=5", "#a: environment: HOPPER_QUIET isn't one of hopper's settings"),
                           ("@move +one +two", "#a: postprocess: two steps are called print")):
            text = HEAD + f"+one = https://x.org/a/print.git\n+two = https://x.org/b/print.git\n#a = ({parts})\n$in > #a\n"
            with self.assertRaises(HopError) as refused:
                compile_hop(text, "test.hop")
            said, = refused.exception.errors
            self.assertEqual((said.line, said.column), (7, 1))
            self.assertIn(why, said.message)


class StackTests(unittest.TestCase):
    """hop's Stack: a .stack and its env file."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        (self.folder / "stack.env").write_text("PROCESSORS=https://gitea.home.lan/hopper-processor\nTOKEN=hush\n")
        (self.folder / "pdf.stack").write_text(PDF)

    def test_opened_and_saved_it_s_the_same(self):
        stack = Stack.open(self.folder / "pdf.stack")
        self.assertEqual((stack.name, stack.hoppers), ("pdf", ["convert", "pdfs", "split"]))
        stack.save(self.folder / "again.stack")
        self.assertEqual((self.folder / "again.stack").read_text(), PDF)

    def test_from_a_hop(self):
        shutil.copy(HOP / "pdf.hop", self.folder)
        self.assertEqual(Stack.open(self.folder / "pdf.hop").to_stack(), PDF)

    def test_a_hop_is_only_read_as_far_as_its_stack(self):
        """A hopper called as the web UI's service is a compose file's trouble, not the stack's."""
        text = HEAD + "#web-ui = (@move)\n$in > #web-ui\n"
        self.assertEqual(Stack.read(text).hoppers, ["web-ui"])
        with self.assertRaisesRegex(HopError, "already has a service called web-ui"):
            compile_hop(text)

    def test_to_json_with_its_env_file(self):
        found = json.loads(Stack.open(self.folder / "pdf.stack").to_json())
        self.assertEqual(found["hoppers"][0]["process"]["location"], "https://gitea.home.lan/hopper-processor/pdf_printer.git")
        self.assertNotIn("variables", found)

    def test_a_json_has_what_the_env_file_gives_its_hoppers(self):
        """Who they run as, by value; a secret, by its name."""
        (self.folder / "stack.env").write_text("PROCESSORS=https://p\nPUID=1026\nTZ=UTC\nAPPRISE_URLS=gotify://hush\n")
        self.assertEqual(json.loads(Stack.open(self.folder / "pdf.stack").to_json())["hoppers"][0]["environment"],
                         {"APPRISE_URLS": "${APPRISE_URLS}", "PUID": "1026", "TZ": "UTC"})

    def test_another_env_file_is_another_machine(self):
        (self.folder / "other.env").write_text("PROCESSORS=https://other/p\nBOOKS=/volume3/b\n")
        found = json.loads(Stack.open(self.folder / "pdf.stack", env_file=self.folder / "other.env").to_json())
        self.assertEqual(found["hoppers"][2]["input"], "/volume3/b/_download")

    def test_with_no_env_file_it_opens_and_only_a_json_is_refused(self):
        (self.folder / "stack.env").unlink()
        stack = Stack.open(self.folder / "pdf.stack")
        self.assertEqual(stack.to_stack(), PDF)
        with self.assertRaisesRegex(ContractError, "PROCESSORS has no value"):
            stack.to_json()

    def test_only_one_of_its_hoppers(self):
        one = Stack.open(self.folder / "pdf.stack").only("split")
        self.assertEqual((one.hoppers, one.design.variables), (["split"], {"BOOKS": "/volume2/books"}))
        self.assertEqual(json.loads(one.to_json())["hoppers"][0]["input"], "/volume2/books/_download")
        with self.assertRaisesRegex(ContractError, "no hopper called nobody in pdf"):
            one.only("nobody")

    def test_an_env_files_values_are_never_shown(self):
        stack = Stack.open(self.folder / "pdf.stack")
        self.assertEqual(stack.env.all()["TOKEN"], "hush")
        self.assertNotIn("hush", repr(stack) + str(stack) + stack.to_stack() + stack.to_json())


class CrossingTests(unittest.TestCase):
    """A hopper with its input in one share and its output in another. hopper renames files from its workspace
    into its output and its unprocessed folder, so those three have to be together."""
    HEAD = "stack s\n$from = <FROM>\n<FROM> = /volume2/downloads\n$to = /volume2/movies\n$in = $from(films)\n$out = $to(sorted)\n"

    def compiled(self, *lines):
        return compile_hop(self.HEAD + "\n".join(lines) + "\n", "s.hop")

    def hopper(self, compiled, name):
        return next(hopper for hopper in compiled.design.hoppers if hopper["name"] == name)

    def test_it_works_on_its_output_s_side(self):
        found = self.compiled("#a = (@move)", "$in > #a > $out")
        a = self.hopper(found, "a")
        self.assertEqual((a["workspace"], a["unprocessed"]), ("/volume2/movies/.hopper/a", "/volume2/movies/_unprocessed"))
        self.assertEqual([(mistake.level, mistake.line) for mistake in found.mistakes], [("warning", 8)])
        self.assertIn("reflink can't go from one share to another", found.mistakes[0].message)
        self.assertIn("HOPPER_WORKSPACE: /volume2/movies/.hopper/a", found.text)
        self.assertEqual(found.text.count("- /volume2/movies:/volume2/movies"), 1)
        self.assertIn("- ${FROM:-/volume2/downloads}:${FROM:-/volume2/downloads}", found.text)

    def test_its_staging_says_whether_it_was_meant(self):
        for staging, level in (("copy", []), ("reflink", ["problem"])):
            found = self.compiled(f"^s = ^base(--staging {staging})", "#a = (^s @move)", "$in > #a > $out")
            self.assertEqual([mistake.level for mistake in found.mistakes], level)

    def test_what_s_said_isn_t_changed(self):
        found = self.compiled("#a = (@move)", "$bad = $from(bad)", "$in > #a > $out 2> $bad")
        self.assertEqual(self.hopper(found, "a")["unprocessed"], "${FROM}/bad")
        self.assertEqual([mistake.level for mistake in found.mistakes], ["problem"])

    def test_one_fed_by_what_it_sets_aside(self):
        """That pipe is on its output's side too."""
        found = self.compiled("#a = (@move)", "#b = (@move)", "$odd = $to(odd)", "$in > #a > $out", "#a 2| #b > $out 2> $odd")
        self.assertEqual([self.hopper(found, "a")["unprocessed"], self.hopper(found, "b")["input"]], ["/volume2/movies/.hopperstack/s/b"] * 2)
        self.assertNotIn("workspace", self.hopper(found, "b"))
        self.assertEqual([mistake.level for mistake in found.mistakes if mistake.level == "problem"], [])

    def test_two_folders_of_one_share_are_one_mount(self):
        text = "stack s\n$in = /volume2/books/_in\n$out = /volume2/books/out\n#a = (@move)\n$in > #a > $out\n"
        found = compile_hop(text, "s.hop")
        self.assertEqual((found.mistakes, "workspace" in found.design.hoppers[0]), ([], False))
        self.assertIn("- /volume2/books:/volume2/books\n", found.text)
        self.assertEqual(found.text.count("/volume2/books/"), 2)

    def test_a_share_is_mounted_as_it_s_written(self):
        found = compile_hop("stack s\n$x = //nas/share\n$in = $x(in)\n#a = (@move)\n$in > #a\n", "s.hop")
        self.assertIn("- //nas/share://nas/share\n", found.text)

    def test_printed_and_compiled_again_it_s_the_same(self):
        found = self.compiled("#a = (@move)", "$in > #a > $out")
        printed = print_hop(read_stack(found.text), "s.yaml", ComposeFile(found.text))
        self.assertNotIn("HOPPER_WORKSPACE", printed)
        self.assertEqual(compile_hop(printed, "s.hop", onto=found.text).text, found.text)


if __name__ == "__main__":
    unittest.main()
