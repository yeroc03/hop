"""The .hop language (hop.language): its compiler. test_printer.py has the way back.

stacks/hop holds the examples as .hop files, each beside the compose
file it compiles to (written by the compiler, read through by hand). Being in
stacks/, those files are also round-tripped and given to docker compose by
the other tests, like every test stack.
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import HEAD, HOP, TESTS, compiled, examples, stack_text, to_yaml

from hop import formats, mounts, yaml
from hop.compose import ComposeFile
from hop.language import HopError, compile_hop
from hop.language.names import with_version
from hop.language.printer import print_hop
from hop.language.tokens import tokens
from hop.templates import Setup, next_web_port
from hopper import config
from hopper.spec import contract, design

VALUES = {"PROCESSORS": "http://g/p", "POSTPROCESSORS": "http://g/q", "INBOX": "/volume2/inbox"}


def errors(text: str) -> list[str]:
    """The errors compiling text gives, as line:column: message."""
    try:
        compiled(text)
    except HopError as error:
        return [f"{e.line}" + (f":{e.column}" if e.column else "") + f": {e.message}" for e in error.errors]
    raise AssertionError("it compiled")


def said(text: str, level: str) -> list[str]:
    return [f"{m.line}: {m.message}" for m in compiled(text).said if m.level == level]


def said_unpinned(text: str) -> list[str]:
    return [line for line in said(text, "warning") if "isn't pinned" in line]


def hopper(text: str, name: str = "a") -> dict:
    """What the .stack says of one hopper."""
    return next(item for item in compiled(text).stack.design.hoppers if item["name"] == name)


def runs(text: str, name: str = "a") -> str:
    """The processor of one hopper, as hopper is given it."""
    return yaml.process_line(hopper(text, name)["process"])


def shapes(stack) -> list[dict]:
    """What each hopper of a stack runs from, whatever words that's written in."""
    found = [vars(one) for one in design.resolve(stack, VALUES).hoppers]
    return [{**one, **mounts.places(one, {}), "docker": {}} for one in found]


class ExampleTests(unittest.TestCase):

    def test_every_example_compiles_to_the_file_beside_it(self):
        self.assertGreaterEqual(len(examples()), 10)
        for hop in examples():
            with self.subTest(hop.name):
                self.assertEqual(to_yaml(hop.read_text(), made_from=hop.name, web_ui=True), hop.with_suffix(".yaml").read_text())
                self.assertFalse(compiled(hop.read_text()).has_problems)

    def test_read_back_the_file_is_the_same_stack_and_nothing_is_wrong_with_it(self):
        for hop in examples():
            with self.subTest(hop.name):
                back = formats.read(hop.with_suffix(".yaml").read_text(), "x.yaml", HOP)
                self.assertEqual([m.message for m in back.said if m.level in ("error", "problem")], [])
                self.assertEqual(shapes(back.stack.design), shapes(compiled(hop.read_text()).stack.design))

    def test_shuffled_lines_build_the_same_file(self):
        """Every graph line is a fact, and declarations can go in any order: only
        the hoppers' declarations (the services' order) and glob lines (the
        first match wins) keep their order among themselves."""
        for hop in examples():
            text = hop.read_text()
            expected = to_yaml(text)
            for seed in range(5):
                with self.subTest(hop.name, seed=seed):
                    self.assertEqual(to_yaml(shuffled(text, seed)), expected)


def shuffled(text: str, seed: int) -> str:
    """The file's statements in another order: the stack's name first, hopper
    declarations and glob lines each kept in their own order."""
    chunks, current, depth = [], [], 0
    for line in text.splitlines():
        if not current and (not line.strip() or line.lstrip().startswith("//")):
            continue
        current.append(line)
        depth += line.count("(") - line.count(")")
        if depth == 0 and not line.rstrip().endswith("|"):
            chunks.append("\n".join(current))
            current = []

    def kind(chunk):
        found = tokens(chunk)
        if found[0].kind == "hopper" and found[1].kind == "equals":
            return "hopper"
        if found[0].kind in ("hopper", "folder") and found[1].kind != "equals" \
                and any(t.kind == "word" for t in found):
            return "globs"
        return "free"

    first, rest = chunks[0], chunks[1:]
    order = list(range(len(rest)))
    random.Random(seed).shuffle(order)
    moved = [rest[i] for i in order]
    for group in ("hopper", "globs"):
        in_order = iter([chunk for chunk in rest if kind(chunk) == group])
        moved = [next(in_order) if kind(chunk) == group else chunk for chunk in moved]
    return "\n".join([first, *moved]) + "\n"


class MediaTests(unittest.TestCase):

    def test_media_hop_runs_what_the_nas_runs(self):
        """The test that matters (hop-compiler.md): media.hop compiles to the
        hoppers of the NAS's media stack. Compared by what each hopper uses,
        not bytes: the NAS file writes HOPPER_OUTPUT: sorted, the compiler the
        whole path."""
        made, nas = compiled((HOP / "media.hop").read_text()).stack.design, yaml.read(stack_text("nas/media.yaml")).design
        self.assertEqual(shapes(made), shapes(nas))


class TokenTests(unittest.TestCase):

    def kinds(self, text):
        return [(t.kind, t.text) for t in tokens(text) if t.kind != "end"]

    def test_operators_variables_and_quoted_words(self):
        self.assertEqual(self.kinds('$in > #tv 2> $x 2| #anime | #b , <TV> "a b"'), [
            ("folder", "in"), ("fill", ">"), ("hopper", "tv"), ("aside", "2>"), ("folder", "x"),
            ("aside_pipe", "2|"), ("hopper", "anime"), ("pipe", "|"), ("hopper", "b"), ("comma", ","),
            ("variable", "TV"), ("word", "a b")])

    def test_inside_parentheses_only_names_and_words(self):
        found = [t for t in tokens('@f = @filebot(--filter "minutes >= 3" a,b x>y //nas/share)')
                 if t.kind == "word"]
        self.assertEqual([(t.text, t.quoted) for t in found], [
            ("--filter", False), ("minutes >= 3", True), ("a,b", False), ("x>y", False), ("//nas/share", False)])

    def test_a_field_or_bracket_is_kept_whole(self):
        found = [t.text for t in tokens("$x = $r(a/{mtime:%Y %m}/{name}) ; #s *.[jJ]pg > $x") if t.kind == "word"]
        self.assertEqual(found, ["a/{mtime:%Y %m}/{name}", "*.[jJ]pg"])

    def test_1_and_its_arrow_are_one_operator_as_in_the_shell(self):
        self.assertEqual(self.kinds("#a 1> $x"), [("hopper", "a"), ("fill", "1>"), ("folder", "x")])
        self.assertEqual(self.kinds("#a 1| #b"), [("hopper", "a"), ("pipe", "1|"), ("hopper", "b")])
        self.assertEqual(self.kinds("#a 1 | #b")[1:3], [("word", "1"), ("pipe", "|")])
        self.assertEqual(self.kinds("#a 1|\n#b")[1:], [("pipe", "1|"), ("hopper", "b")])     # goes on, as | does
        for text, word in (("#a 1 > $x", "1"), ("#a *.mp1> $x", "*.mp1"), ("#a 11> $x", "11"), ('#a "1"> $x', "1")):
            with self.subTest(text):                    # a glob, then >
                self.assertEqual(self.kinds(text)[1:3], [("word", word), ("fill", ">")])

    def test_a_preprocessors_name(self):
        self.assertEqual(self.kinds("^patient = ^base(--quiet 10m)"), [
            ("preprocessor", "patient"), ("equals", "="), ("preprocessor", "base"), ("open", "("),
            ("word", "--quiet"), ("word", "10m"), ("close", ")")])

    def test_a_comment_is_a_line_or_the_end_of_one(self):
        text = "// a note\n$a > #b |    // goes on\n//between\n  #c // and\n#c > $d ; #c 2> $e // a ; and a (\n#d > $e //\n"
        statements = " ".join(t.raw or ";" for t in tokens(text))
        self.assertEqual(statements, "$a > #b | #c ; #c > $d ; #c 2> $e ; #d > $e ;")

    def test_two_slashes_that_arent_a_comment(self):
        for text in ("$nas = //nas/share", "@custom = https://example.org/x.git@v2", '$odd = "/volume1/a // b"',
                     "@names = @run(*.json jq -n .a // .b)", "@names = @run('jq \".a // .b\"'\n  // .c)"):
            with self.subTest(text):
                self.assertEqual([t.raw for t in tokens(text + "   // a note")], [t.raw for t in tokens(text)])
                self.assertIn("//", " ".join(t.raw for t in tokens(text)))

    def test_a_comment_that_forgot_its_space_says_so(self):
        for text, at in (("#a = (@move)   //note\n$in > #a > $out\n", "5:16"),
                         ("#a = (@move)\n$in > #a > $out //note\n", "6:17"),
                         ("#a = (@move)\n$in > #a\n#a *.pdf //note\n", "7:10")):
            with self.subTest(text):
                self.assertIn(f"{at}: a comment is // and a space: // like this", errors(HEAD + text)[0])

    def test_an_attached_open_is_a_binding(self):
        found = [t for t in tokens("@a = @b(x) ; #h = (@a)") if t.kind == "open"]
        self.assertEqual([t.attached for t in found], [True, False])


class ErrorTests(unittest.TestCase):
    """Each error message, at its line and column: the list of what the parser
    and the names refuse."""

    def assertError(self, text, expected):
        found = errors(text)
        self.assertTrue(any(expected in e for e in found), f"{expected!r} not in {found}")

    def test_the_file_starts_with_its_stack(self):
        self.assertError("$a = /x\n", "1:1: a .hop file starts with its stack's name")
        self.assertError("stack a\nstack b\n", "2:1: a .hop file is one stack")
        self.assertError("stack Bad!\n", "1:7: the stack's name 'Bad!' must be lower-case")

    def test_tokens(self):
        self.assertError(HEAD + "#a = (@ *)\n$in > #a\n", "5:7: a sigil is always followed by a name")
        self.assertError(HEAD + "#a = (@move\n$in > #a\n", "5:6: this ( is never closed")
        self.assertError(HEAD + "#a = @move)\n", "5:11: a ) with no ( before it")
        self.assertError(HEAD + '@f = @move("abc)\n', '5:12: this " is never closed')
        self.assertError(HEAD + "#a = (@move)\n#a < $in\n", "6:4: < starts a stack variable")
        self.assertError("stack s\n<nope> = /x\n", "2:1: a stack variable is upper case: <NOPE>")
        self.assertError(HEAD + "#a = (@move)\n$root/x > #a\n", "6:6: a name is letters, digits")
        self.assertError(HEAD + "#a = (@move)\n$in > #a |\n", "the file ends after |")

    def test_declarations(self):
        self.assertError(HEAD + "+x = @move(a)\n", "5:6: +x is a step, but @move is a processor")
        self.assertError(HEAD + "#a = ()\n", "5:6: every hopper names its process")
        self.assertError(HEAD + "#a = (@move @none)\n", "5:13: a hopper runs one processor, not 2")
        self.assertError(HEAD + "@f = @move (x)\n", "5:12: no space between a name and its parentheses")
        self.assertError(HEAD + "#a = (@move) ⋯\n$in > #a\n", "5:14: ⋯ marks what a reading")
        self.assertError(HEAD + "$in = $root(again)\n", "5:1: $in is declared twice (first: line 3)")
        self.assertError(HEAD + "@move = move\n", "5:1: @move is declared twice (first: hopper's own)")
        self.assertError(HEAD + "#Bad = (@move)\n$in > #Bad\n", "5:1: #Bad must be lower-case")

    def test_names(self):
        self.assertError(HEAD + "$in > #nope\n", "5:7: #nope is never declared")
        self.assertError(HEAD + "#a = (@nope)\n$in > #a\n", "5:7: @nope is never declared")
        self.assertError(HEAD + "#a = (@move +nope)\n$in > #a\n", "5:13: +nope is never declared, and isn't one of hopper's own")
        self.assertError("stack s\n$a = $b(x)\n$b = $a(y)\n#h = (@move)\n$a > #h\n", "bound from itself")
        self.assertEqual(len(errors("stack s\n$a = $b(x)\n$b = $a(y)\n#h = (@move)\n$a > #h\n")), 1)
        with self.assertRaises(HopError) as refused:            # whoever has a catalog (hopper-yard) looks it up in it
            compile_hop(HEAD + "@f = nothing\n#a = (@f)\n$in > #a\n", {"filebot": "http://g/filebot.git"}.get)
        self.assertIn("nothing: the catalog of processors has no nothing", refused.exception.errors[0].message)
        # With no catalog, a short name isn't checked: it's written through ${PROCESSORS}.
        made = compile_hop(HEAD + "@f = nothing\n#a = (@f)\n$in > #a\n").design
        self.assertEqual(made.hoppers[0]["process"], {"kind": "git", "location": "${PROCESSORS}/nothing.git"})

    def test_folders(self):
        self.assertError(HEAD + "$bad = $root(/abs)\n", "5:14: a folder's argument is relative to $root")
        self.assertError(HEAD + "$bad = $root(../up)\n", "5:14: a folder's argument is relative")
        self.assertError("stack s\n$r = /volume2/x/\n", "2:6: no trailing slash: /volume2/x")
        self.assertError("stack s\n$r = volume2\n", "2:6: a root is an absolute path or a <VARIABLE>")
        self.assertError(HEAD + "$t = $root(x/{name})\n$u = $t(y)\n", "6:6: $t has fields ({name})")
        self.assertError(HEAD + "$t = $root(x/{name})\n#a = (@move)\n$t > #a\n",
                         "7:1: $t has fields ({name}): a hopper watches a folder")

    def test_settings(self):
        self.assertError(HEAD + "#a = (@move HOPPER_OUTPUT=x)\n$in > #a\n", "HOPPER_OUTPUT is the graph's")
        self.assertError(HEAD + "#a = (@move HOPPER_GIT_TOKEN=x)\n$in > #a\n", "is a secret")
        self.assertError(HEAD + "#a = (@move A=1 A=2)\n$in > #a\n", "A is set twice")

    def test_preprocessors(self):
        self.assertError(HEAD + "#a = (^nope @move)\n$in > #a\n", "5:7: ^nope is never declared")
        self.assertError(HEAD + "default ^nope\n", "5:9: ^nope is never declared")
        self.assertError(HEAD + "^base = ^base(--quiet 5m)\n", "5:1: ^base is declared twice (first: hopper's own)")
        self.assertError(HEAD + "^fast = fastintake:v1\n", "5:9: hopper has one preprocessor, ^base")
        self.assertError(HEAD + "^p = @move(x)\n", "5:6: ^p is a preprocessor, but @move is a processor")
        self.assertError(HEAD + "^a = ^b(--quiet 5m)\n^b = ^a(--quiet 6m)\n", "bound from itself")
        self.assertError(HEAD + "#a = (^ @move)\n", "5:7: a sigil is always followed by a name (^name)")
        self.assertError(HEAD + "#a = (@move ^base)\n$in > #a\n", "5:13: a preprocessor goes first")
        self.assertError(HEAD + "#a = (^base ^base @move)\n$in > #a\n", "5:13: a hopper has one preprocessor")
        self.assertError(HEAD + "#a = (^base)\n$in > #a\n", "5:6: every hopper names its process")
        self.assertError(HEAD + "default ^base ^base\n", "5:15: the stack's default preprocessor is already")
        self.assertError(HEAD + "#a = (^default @move)\n$in > #a\n", "5:7: ^default is never declared: ^default = ^base(")

    def test_default_sets_the_preprocessor_and_the_folders_only(self):
        """Each hopper names its own processor and steps (decided by the owner)."""
        for line in ("default @move", "default +notify", "default > $out @move"):
            with self.subTest(line):
                self.assertError(HEAD + f"#a = (@move)\n$in > #a\n{line}\n",
                                 "default sets ^preprocessor, > $folder and 2> $folder: nothing else")

    def test_a_preprocessors_parameters(self):
        for given, expected in (
                ("--quite 5m", "5:12: --quite isn't one of ^base's parameters: they're --quiet, --stalled"),
                ("10m", "5:12: 10m isn't one of ^base's parameters"),
                ("--quiet", "5:12: --quiet is followed by its value"),
                ("--quiet --scan 5s", "5:12: --quiet is followed by its value"),
                ("--quiet 5m --quiet 6m", "5:23: --quiet is given twice"),
                ("--quiet 120", "5:20: --quiet is a time, a whole number and its unit (90s, 10m, 2h), not 120"),
                ("--quiet soon", "5:20: --quiet is a time"),
                ("--quiet 0s", "5:20: --quiet must be at least 1"),
                ("--stalled 90s", "5:22: --stalled is in whole minutes, not 90s"),
                ("--max-files many", "5:24: --max-files must be a whole number, not 'many'"),
                ("--staging teleport", "5:22: --staging must be one of reflink, reflink-or-copy, copy"),
                ("--first-scan later", "5:25: --first-scan must be"),
                ('--temp-patterns ""', "5:28: --temp-patterns has no value")):
            with self.subTest(given):
                self.assertError(HEAD + f"^p = ^base({given})\n#a = (^p @move)\n$in > #a\n", expected)
        self.assertError(HEAD + "#a = (^base(--max-files 5) @move HOPPER_MAX_FILES=6)\n$in > #a\n",
                         "5:34: HOPPER_MAX_FILES is set twice: ^base gives it too")

    def test_graph_lines(self):
        self.assertError(HEAD + "hello world\n", "5:1: a line is a keyword")
        self.assertError(HEAD + "#a = (@move)\n#a\n", "6:1: #a alone says nothing")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a, #b\n", "a folder feeds one hopper")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a > $out > #b\n",
                         "> puts files in a $folder: a hopper is fed with |")
        self.assertError(HEAD + "#a = (@move)\n$in > #a *.x 2> $out\n", "6:10: no globs before 2>")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a *.x 2| #b\n", "no globs before 2|")
        self.assertError(HEAD + "#a = (@move)\n", "#a is never in the graph")

    def test_what_a_hopper_has_one_of(self):
        self.assertError(HEAD + "#a = (@move)\n$in > #a\n$out > #a\n", "#a watches $in (line 6) and $out")
        self.assertError(HEAD + "#a = (@move)\n$in > #a > $out\n#a > $in\n", "#a fills $out (line 6) and $in")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n#c = (@move)\n$in > #a | #c\n$out > #b | #c\n",
                         "9:13: #c is fed already, by #a (line 8): a merge needs a named folder")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a > $out\n#a | #b\n",
                         "#a has one output: it already fills $out")
        self.assertError(HEAD + "#a = (@move)\n$in > #a | #a\n", "can't feed itself")

    def test_the_rules_of_2_pipe(self):
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a 2| #b > $out\n",
                         "#b takes #a's leftovers through 2|, so it sets aside somewhere of its own")
        self.assertError(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a 2> $out 2| #b 2> $out\n",
                         "a hopper with 2| has no 2> of its own")

    def test_a_processor_s_folder_with_a_space_is_one_word(self):
        self.assertEqual(hopper(HEAD + '@mine = "/volume2/x/my code"\n#a = (@mine(--fast))\n$in > #a\n')["process"],
                         {"kind": "path", "location": "/volume2/x/my code", "arguments": ["--fast"]})

    def test_a_pipe_that_cant_be_made_is_cited_at_its_own_line(self):
        text = HEAD + "@f = filebot:v1\n#a = (@f)\n#b = (@move)\n#c = (@move)\n#d = (@move)\n" \
                      "$in > #a\n#a 2| #d > $out 2> $root\n#a | #b\n#a | #c\n"
        self.assertTrue(errors(text)[0].startswith("12: can't join #a to what it feeds"), errors(text))

    def test_a_dollar_in_a_folder_is_an_error(self):
        """compose would read a variable there, and the hopper fill another folder."""
        for text, at in (("$books = /volume2/bo$oks\n", "5:10"), ("$sold = $out(so$ld)\n", "5:14"),
                         ("<BOOKS> = /volume2/bo$oks\n$books = <BOOKS>\n", "5:11")):
            with self.subTest(text):
                self.assertIn(f"{at}: compose would read a variable at the $ in ", errors(HEAD + text + "#a = (@move)\n$in > #a\n")[0])
        text = HEAD + "$dated = $out({mtime:%Y}/$5/{name})\n#a = (@move)\n$in > #a > $dated\n"
        self.assertEqual(runs(text), "move\n{mtime:%Y}/$5/{name}")      # move's, not compose's
        self.assertIn("{mtime:%Y}/$$5/{name}", to_yaml(text))

    def test_an_env_file_s_name_is_a_plain_one(self):
        for name in ("*.env", "{a}.env", '"a #b"', "&a"):       # each means something else in YAML
            with self.subTest(name):
                self.assertEqual(errors(f"stack s\nenv {name}\n"),
                                 [f"2:5: {name} can't be an env file's name: letters, digits, spaces and . / _ - + @"])
        for name in ("stack.env", "../shared/home-lab.env", "/volume1/docker/.env", '"my stack.env"'):
            with self.subTest(name):
                self.assertEqual(hopper(HEAD + f"env {name}\n#a = (@move)\n$in > #a\n")["docker"]["env_file"], name.strip('"'))


class EnvFilesTests(unittest.TestCase):
    """A stack with several env files: each hopper reads them all, and the last one wins, as in compose."""

    STACK = HEAD.replace("$root = /volume2/x", "<X> = /volume2/x\n$root = <X>") + "ENV\n#a = (@move)\n#b = (@move)\n$in > #a | #b > $out\n"

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def files(self, **said: str) -> None:
        for name, text in said.items():
            (self.folder / f"{name}.env").write_text(text)

    def test_on_one_line_or_several(self):
        for lines in ("env a.env b.env", "env a.env\nenv b.env", "environment a.env\nenv b.env"):
            with self.subTest(lines):
                text = self.STACK.replace("ENV", lines)
                self.assertEqual(hopper(text)["docker"], {"env_file": ["a.env", "b.env"]})
                file = ComposeFile(to_yaml(text))
                self.assertEqual([file.env_files(name) for name in "ab"], [["a.env", "b.env"]] * 2)
        self.assertEqual(hopper(self.STACK.replace("ENV", "env a.env"))["docker"], {"env_file": "a.env"})

    def test_the_web_page_reads_them_too(self):
        self.assertEqual(ComposeFile(to_yaml(self.STACK.replace("ENV", "env a.env b.env"), web_ui=True)).env_files("web-ui"), ["a.env", "b.env"])

    def test_a_hopper_that_s_new_in_a_file_reads_them_all(self):
        file = to_yaml(HEAD + "#c = (@move)\n$in > #c\n", setup=Setup(env_file=["a.env", "b.env"]), web_ui=True)
        self.assertIn("    env_file:\n      - a.env\n      - b.env\n", file)
        self.assertEqual([ComposeFile(file).env_files(name) for name in ("c", "web-ui")], [["a.env", "b.env"]] * 2)

    def test_the_last_one_wins_every_time(self):
        """Which one did was chance: they went through a set, whose order is another in every process."""
        self.files(a="X=/volume2/a\n", b="X=/volume2/b\n")
        for files, share in (("a.env b.env", "b"), ("b.env a.env", "a")):
            (self.folder / "s.hop").write_text(self.STACK.replace("ENV", f"env {files}"))
            for seed in "0123456":
                with self.subTest(files, seed=seed):
                    done = subprocess.run([sys.executable, "-m", "hop", str(self.folder / "s.hop"), "-t", "json"], capture_output=True, text=True,
                                          cwd=TESTS.parent, env={**os.environ, "PYTHONHASHSEED": seed})
                    self.assertEqual(json.loads(done.stdout)["hoppers"][0]["input"], f"/volume2/{share}/_in", done.stderr)

    def test_the_folder_s_own_env_file_comes_first_unless_it_s_named(self):
        (self.folder / ".env").write_text("X=/volume2/dot\n")
        self.files(a="X=/volume2/a\n")
        for line, share in (("env a.env", "a"), ("env .env a.env", "a"), ("env a.env .env", "dot"), ("env b.env", "dot")):
            with self.subTest(line):
                stack = compiled(self.STACK.replace("ENV", line), self.folder).stack
                self.assertEqual(stack.env.all_values()["X"], f"/volume2/{share}")

    def test_a_later_one_can_use_what_an_earlier_one_says(self):
        self.files(a="SHARE=/volume7\n", b="X=${SHARE}/x\n")
        self.assertEqual(compiled(self.STACK.replace("ENV", "env a.env b.env"), self.folder).stack.env.all_values()["X"], "/volume7/x")

    def test_what_isnt_an_env_file_s_name(self):
        for line, why in (("env a.env a.env", "2:11: a.env is there twice"), ("env a.env\nenv a.env", "3:5: a.env is there twice"),
                          ("env a.env, b.env", "2:10: only env files' names go after env, with a space between them"),
                          ("env a.env //note", "2:11: a comment is // and a space")):
            with self.subTest(line):
                self.assertIn(why, errors(f"stack s\n{line}\n")[0])

    def test_printed_and_compiled_back(self):
        file = to_yaml(self.STACK.replace("ENV", 'env a.env "my b.env"'))
        hop = print_hop(yaml.read(file).design)
        self.assertIn('\nenv   a.env "my b.env"\n', hop)
        self.assertEqual(to_yaml(hop), file)

    def test_hoppers_that_read_different_ones_are_named(self):
        file = ComposeFile(to_yaml(self.STACK.replace("ENV", "env a.env")))
        file.set_key("b", "env_file", ["a.env", "b.env"])
        hop = print_hop(yaml.read(file.text()).design)
        self.assertNotIn("\nenv ", hop)
        self.assertIn("//   a reads a.env, and hop has the same env files for every hopper\n"
                      "//   b reads a.env, b.env, and hop has the same env files for every hopper\n", hop)
        self.assertEqual(to_yaml(hop, onto=file.text()), file.text())           # and the file keeps them


class VariableTests(unittest.TestCase):
    """A <NAME>: declared by var, or by being used. Its value is the env file's, else its default's, or it's an error."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        (self.folder / "stack.env").write_text("MOVIES=/volume2/movies\nEMPTY=\n")

    def errors(self, *lines: str, more: dict | None = None) -> list[str]:
        try:
            formats.read("stack s\n" + "\n".join(lines) + "\n", "s.hop", self.folder, more=more)
        except HopError as error:
            return [mistake.said("s.hop") for mistake in error.errors]
        return []

    GRAPH = ("$in = $m(in)", "#a = (@move)", "$in > #a")

    def test_used_it_needs_no_line_of_its_own(self):
        self.assertEqual(self.errors("$m = <MOVIES>", *self.GRAPH), [])
        used, declared = (to_yaml(HEAD.replace("$root = /volume2/x", root) + "#a = (@move)\n$in > #a\n")
                          for root in ("$root = <X>", "var <X>\n$root = <X>"))
        self.assertEqual(used, declared)
        self.assertIn("HOPPER_INPUT: ${X:?}/_in", used)

    def test_used_by_a_folder_it_s_a_variable_in_an_argument_too(self):
        text = "stack s\n$m = <X>\n@t = /dev/t\n#a = (@t(${X}/fonts ${OTHER}))\n$m > #a\n"
        self.assertIn("${X:?}/fonts $${OTHER}", to_yaml(text))

    def test_var_declares_one_that_only_an_argument_uses(self):
        text = "stack s\nvar <Q>\n$m = /volume2/x\n@t = /dev/t\n#a = (@t(--quality ${Q}))\n$m > #a\n"
        self.assertIn("--quality ${Q:?}", to_yaml(text))
        self.assertIn("--quality ${Q:-80}", to_yaml(text.replace("<Q>", "<Q> = 80")))

    def test_before_a_default_var_can_be_left_out(self):
        for name in ("pdf", "tv"):
            text = (HOP / f"{name}.hop").read_text()
            self.assertEqual(to_yaml(re.sub(r"(?m)^<", "var <", text)), to_yaml(text))

    def test_with_no_value_anywhere_it_s_an_error_where_it_s_named(self):
        for lines, at in (((("$m = <TV>",), "2:6")), (("$m = <EMPTY>",), "2:6"), (("$m = <MOVIES>", "var <TV>"), "3:5")):
            with self.subTest(lines):
                name = "EMPTY" if "EMPTY" in lines[0] else "TV"
                self.assertEqual(self.errors(*lines, *self.GRAPH), [f"s.hop:{at}: error: <{name}> has no value: it isn't in stack.env, "
                                                                    f"and has no default here (var <{name}> = ...)"])
        self.assertEqual(self.errors("var <TV> = /volume2/tv", "$m = <TV>", *self.GRAPH), [])
        self.assertEqual(self.errors("$m = <TV>", *self.GRAPH, more={"TV": "/volume2/tv"}), [])       # about to be in it
        self.assertEqual(self.errors("env stack.env b.env", "$m = <TV>", *self.GRAPH), [
            "s.hop:3:6: error: <TV> has no value: it isn't in stack.env or b.env (b.env isn't there), and has no default here (var <TV> = ...)"])

    def test_a_file_about_to_be_written_isnt_missing(self):
        text = "stack s\nenv stack.env new.env\n$m = <TV>\n" + "\n".join(self.GRAPH) + "\n"
        found = formats.read(text, "s.hop", self.folder, more={"TV": "/volume2/tv"})
        self.assertEqual((found.said, formats.write(found, formats.COMPOSE)[1]), ([], []))
        self.assertNotIn("/volume2/tv", formats.write(found, formats.COMPOSE)[0])

    def test_an_organization_is_only_needed_by_a_short_name(self):
        def uses(source): return self.errors("$m = <MOVIES>", f"@f = {source}", "$in = $m(in)", "#a = (@f)", "$in > #a")
        self.assertEqual(uses("filebot:v1"), ["s.hop:3:6: error: <PROCESSORS> has no value: it isn't in stack.env, and has no default here "
                                              "(var <PROCESSORS> = ...). A short name needs it: it's the address of the organization the repository is in"])
        self.assertEqual(uses("http://gitea.home.lan/hopper-processor/filebot:v1"), [])
        self.assertEqual(uses("/volume1/dev/filebot"), [])
        self.assertIn("<HOST> has no value", uses("https://${HOST}/me/filebot:v1")[0])

    def test_by_itself_a_variable_says_nothing(self):
        self.assertEqual(self.errors("<MOVIES>", "$m = <MOVIES>", *self.GRAPH), [
            "s.hop:2:1: error: <MOVIES> by itself says nothing: write var <MOVIES>, or leave it out when a folder uses it ($share = <MOVIES>)"])

    def test_what_var_isn_t_for(self):
        for line, why in (("var", "2:1: error: var is followed by a variable: var <MOVIES>"), ("var movies", "2:5: error: var is followed by a variable"),
                          ("var $m = /x", "2:5: error: var is followed by a variable"), ("var <A> <B>", "2:9: error: nothing goes after var <A>, not <B>"),
                          ("var <A> =", "2:5: error: <A> = what?")):
            with self.subTest(line):
                self.assertIn(why, self.errors(line)[0])
        self.assertIn("3:5: error: <A> is declared twice (first: line 2)", self.errors("var <A> = 1", "var <A>")[0])


class VersionTests(unittest.TestCase):
    """A version goes after a colon, in a short name and an address alike. hopper has it after an @."""

    def test_an_address_with_a_version(self):
        for said, hoppers in (("https://example.org/me/x:v1.0", "https://example.org/me/x@v1.0"),
                              ("https://example.org/me/x.git:v1.0", "https://example.org/me/x.git@v1.0"),
                              ("https://example.org/me/x.git@v1.0", "https://example.org/me/x.git@v1.0"),
                              ("http://gitea.lan:3000/me/x:v1", "http://gitea.lan:3000/me/x@v1"),
                              ("http://gitea.lan:3000/me/x", "http://gitea.lan:3000/me/x"), ("http://gitea.lan:3000", "http://gitea.lan:3000"),
                              ("git@github.com:me/x.git:v1", "git@github.com:me/x.git@v1"), ("git@github.com:me/x.git", "git@github.com:me/x.git")):
            with self.subTest(said):
                self.assertEqual(with_version(said), hoppers)
        text = HEAD + "@u = https://example.org/x:v2\n+p = https://example.org/y:v3\n#a = (@u +p)\n$in > #a\n"
        self.assertEqual((hopper(text)["process"]["location"], hopper(text)["postprocess"][0]["location"]),
                         ("https://example.org/x@v2", "https://example.org/y@v3"))
        self.assertEqual(said_unpinned(text), [])

    def test_printed_with_a_colon_and_compiled_back(self):
        for address in ("https://example.org/x@v2", "http://gitea.lan:3000/me/x.git@v1", "http://gitea.lan:3000/me/x", "https://example.org/x@odd~ref"):
            with self.subTest(address):
                file = to_yaml(HEAD + f"@u = {address}\n#a = (@u)\n$in > #a\n")
                hop = print_hop(yaml.read(file).design)
                self.assertEqual(to_yaml(hop), file)
                self.assertEqual("@v" in hop, False)


class PreprocessorTests(unittest.TestCase):
    """^: hopper's own preprocessor, its parameters as hopper's settings."""

    def settings(self, hop: str, name: str = "a") -> dict[str, str]:
        """What a hopper is given beyond its shape."""
        environment = ComposeFile(to_yaml(HEAD + hop)).environment(name)
        return {key: value for key, value in environment.items() if key not in contract.SHAPE}

    def test_each_parameter_is_one_of_hoppers_settings(self):
        hop = ("^p = ^base(--quiet 10m --stalled 2h --scan=10s --max-files 25 --staging copy --first-scan all "
               '--temp-patterns "*.part *.tmp")\n#a = (^p @move)\n$in > #a\n')
        given = self.settings(hop)
        self.assertEqual(given, {
            "HOPPER_QUIET_SECONDS": "600", "HOPPER_STALLED_MINUTES": "120", "HOPPER_SCAN_SECONDS": "10",
            "HOPPER_MAX_FILES": "25", "HOPPER_STAGING": "copy", "HOPPER_FIRST_SCAN": "all",
            "HOPPER_TEMP_PATTERNS": "*.part *.tmp"})
        runs = config.load({"HOPPER_NAME": "a", "HOPPER_INPUT": "/volume2/x/_in", **given})     # hopper takes them
        self.assertEqual((runs.quiet_seconds, runs.stalled_minutes, runs.temp_patterns), (600, 120, ("*.part", "*.tmp")))

    def test_unwritten_it_writes_nothing(self):
        for hop in ("#a = (@move)\n$in > #a\n", "#a = (^base @move)\n$in > #a\n"):
            with self.subTest(hop):
                self.assertEqual(self.settings(hop), {})

    def test_a_binding_goes_over_what_it_binds(self):
        hop = "^p = ^base(--quiet 10m --stalled 2h)\n^q = ^p(--quiet 5m)\n#a = (^q(--max-files 3) @move)\n$in > #a\n"
        self.assertEqual(self.settings(hop), {"HOPPER_QUIET_SECONDS": "300", "HOPPER_STALLED_MINUTES": "120",
                                              "HOPPER_MAX_FILES": "3"})

    def test_the_stacks_default_is_for_hoppers_that_name_none(self):
        hop = ("default ^p > $out\n^p = ^base(--quiet 10m)\n#a = (@move HOPPER_MAX_FILES=3)\n"
               "#b = (^base @move)\n#c = (^base(--scan 5s) @move)\n#d = (@move HOPPER_QUIET_SECONDS=30)\n"
               "$in > #a\n" + "".join(f"$in_{x} = $root({x})\n$in_{x} > #{x}\n" for x in "bcd"))
        self.assertEqual(self.settings(hop, "a"), {"HOPPER_QUIET_SECONDS": "600", "HOPPER_MAX_FILES": "3"})
        self.assertEqual(self.settings(hop, "b"), {})                               # opts out
        self.assertEqual(self.settings(hop, "c"), {"HOPPER_SCAN_SECONDS": "5"})     # its own, instead
        self.assertEqual(self.settings(hop, "d"), {"HOPPER_QUIET_SECONDS": "30"})   # its own setting wins
        self.assertEqual(hopper(HEAD + hop)["output"], "/volume2/x/out")


class WholeWordTests(unittest.TestCase):
    """@all and @none: a whole command in a word, which hopper takes no arguments after."""

    def test_they_compile_to_hopper_s_words(self):
        for word in ("all", "none"):
            with self.subTest(word):
                text = HEAD + f"#a = (@{word} +delete)\n$in > #a > $out\n"
                self.assertEqual(runs(text), word)
                self.assertEqual(compiled(text).said, [])

    def test_they_take_no_arguments(self):
        for text, where in (("#a = (@none(x))\n$in > #a\n", "5:7"), ("#a = (@all(*.pdf))\n$in > #a\n", "5:7"),
                            ("@some = @all(*.pdf)\n#a = (@some)\n$in > #a\n", "5:9")):
            with self.subTest(text):
                [said] = errors(HEAD + text)
                self.assertTrue(said.startswith(where), said)
                self.assertIn("takes no arguments", said)

    def test_glob_lines_are_move_s(self):
        self.assertIn("runs @all, not @move", said(
            HEAD + "#a = (@all)\n$in > #a > $out\n$x = $out(x)\n#a *.pdf > $x\n", "problem")[0])

    def test_the_names_are_taken(self):
        self.assertIn("@all", errors(HEAD + "@all = filebot:v1\n#a = (@all)\n$in > #a\n")[0])


class SpellingTests(unittest.TestCase):
    """name is stack, environment is env, 1> is >, 1| is |."""

    def test_either_spelling_compiles_to_the_same_file(self):
        for hop in examples():
            one = hop.read_text()
            other = re.sub(r"(?m)^stack ", "name ", one)
            other = re.sub(r"(?m)^env ", "environment ", other)
            other = re.sub(r"(?m)^(?!//|[@<])(.*)$", lambda line: re.sub(r"(?<=\s)([>|]) ", r"1\1 ", line[0]), other)
            with self.subTest(hop.name):
                self.assertIn(" 1> " if " > " in one else "name ", other)
                self.assertEqual(to_yaml(other), to_yaml(one))

    def test_two_spellings_are_still_one_of_each(self):
        self.assertIn("2:1: a .hop file is one stack: it's already called a", errors("stack a\nname b\n"))
        self.assertIn("6:16: the stack's default 1> is already $out",
                      errors(HEAD + "#a = (@move)\ndefault > $out 1> $in\n$in > #a\n"))

    def test_errors_use_the_word_that_was_written(self):
        self.assertIn("1:1: name is followed by the stack's name", errors("name\n"))
        self.assertIn("2:1: environment is followed by the env file's name (stack.env), or several",
                      errors("name a\nenvironment\n"))

    def test_a_file_called_1_is_a_glob_with_a_space_or_quotes(self):
        for line in ("#a 1 > $out", '#a "1"> $out'):
            with self.subTest(line):
                self.assertIn("1 {parent}/{name}", runs(HEAD + f"#a = (@move)\n$in > #a > $out\n{line}\n"))


class ProblemTests(unittest.TestCase):
    """What compiles but is wrong (problems), and what's worth saying (warnings, notes)."""

    def test_a_glob_line_outside_its_hoppers_output(self):
        text = HEAD + "$shots = $root(shots)\n#split = (@move)\n#pdfs = (@move)\n" \
                      "$in > #split\n#split *.pdf | #pdfs > $out\n#split Screenshot* > $shots\n"
        found = said(text, "problem")
        self.assertEqual(len(found), 1)
        self.assertIn("10: #split's rule for Screenshot* goes to $shots, outside its output, where its | "
                      "branches are: nothing reaches $shots", found[0])
        self.assertNotIn("Screenshot", runs(text, "split"))

    def test_fields_and_globs_are_moves(self):
        text = HEAD + "$dated = $root(d/{mtime:%Y}/{name})\n@f = filebot\n#a = (@f)\n" \
                      "$in > #a > $dated\n#a *.x > $out\n"
        found = said(text, "problem")
        self.assertTrue(any("$dated has fields ({mtime:%Y}/{name}), which only @move fills" in f for f in found))
        self.assertTrue(any("#a runs @f, not @move: glob lines are move's rules" in f for f in found))

    def test_the_checks_problems_are_cited_in_hops_words(self):
        text = HEAD + "$y = /volume2/y\n$yo = $y(o)\n#a = (@move)\n#b = (@move)\n$in > #a | #b > $yo\n"
        self.assertEqual((said(text, "problem"), said(text, "warning")),
                         ([], ["9: b gets its files from the share $root and puts them in $y: each may be copied in full, "
                               "as a reflink can't go from one share to another (staging copy says you know)"]))
        text = HEAD + "#a = (@move)\n#b = (@move)\n$in > #a\n$in > #b\n"
        self.assertEqual(said(text, "problem"), ["7: a and b all watch $in: only one hopper may watch a "
                                                 "folder (a splitter can fan it out)"])

    def test_a_splitter_nothing_feeds(self):
        text = HEAD + "#split = (@move)\n#pdfs = (@move)\n#split 2> $root\n#split *.pdf | #pdfs > $out\n"
        self.assertIn("7: split has no input folder: connect it, or give it one", said(text, "problem"))
        self.assertEqual(runs(text, "split"), "move\n*.pdf pdfs/{parent}/{name}")

    def test_overlapping_globs_are_a_warning(self):
        text = HEAD + "$a = $out(a)\n$b = $out(b)\n#s = (@move)\n$in > #s > $out\n" \
                      "#s * > $a\n#s *.jpg > $b\n"
        self.assertEqual(said(text, "warning"),
                         ["10: #s's *.jpg can't match anything: * on line 9 takes those files first "
                          "(the first match wins)"])

    def test_an_unpinned_processor_is_a_warning_once(self):
        text = HEAD + "@f = filebot\n@g = @f(x)\n#a = (@f)\n#b = (@g)\n$in > #a | #b\n"
        self.assertEqual(said(text, "warning"), ["5: @f isn't pinned: its hoppers run whatever its "
                                                 "default branch holds when they start (pin it with :tag)"])
        self.assertEqual(said(text.replace("filebot", "filebot:v1"), "warning"), [])

    def test_taking_from_a_set_aside_folder_is_a_note(self):
        found = said((HOP / "tv.hop").read_text(), "note")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("29: #anime watches $retry, where #tv sets aside"))

    def test_a_missing_env_file_is_a_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            said = formats.write(compiled(HEAD + "#a = (@move)\n$in > #a\n", Path(folder)), formats.COMPOSE)[1]
        self.assertEqual([(m.level, m.message.split(":")[0]) for m in said], [("warning", "stack.env isn't there yet")])


class WritingTests(unittest.TestCase):

    def test_an_argument_reaches_hopper_as_written(self):
        """Four layers of quoting: .hop's, hopper's split, YAML, compose's $."""
        text = HEAD + "@m = /modules/m\n+stash = /steps/stash.py\n" \
                      "#a = (@m(\"it's $5 {n}\" plain) EXTRA=\"a $b\" +stash(\"x y\"))\n$in > #a\n"
        environment = ComposeFile(to_yaml(text)).environment("a")
        as_compose_gives = {name: value.replace("$$", "$") for name, value in environment.items()}
        self.assertEqual(contract.read_process(as_compose_gives["HOPPER_PROCESS"]).words,
                         ["/modules/m", "it's $5 {n}", "plain"])
        self.assertEqual([step.words for step in contract.read_postprocess(as_compose_gives["HOPPER_POSTPROCESS"])],
                         [["/steps/stash.py", "x y"]])
        self.assertEqual(as_compose_gives["EXTRA"], "a $b")

    def test_processors_from_their_organization_from_a_url_and_from_a_folder(self):
        text = HEAD + "@f = filebot:v1.0\n" \
                      "@u = https://example.org/x.git@v2\n@m = /volume1/docker/hopper/dev/m\n" \
                      "+p = print:v1\n#a = (@f +p)\n#b = (@u)\n#c = (@m)\n$in > #a | #b | #c\n"
        self.assertEqual(hopper(text, "a")["process"], {"kind": "git", "location": "${PROCESSORS}/filebot.git@v1.0"})
        self.assertEqual(hopper(text, "a")["postprocess"], [{"kind": "git", "location": "${POSTPROCESSORS}/print.git@v1"}])
        self.assertEqual(hopper(text, "b")["process"], {"kind": "git", "location": "https://example.org/x.git@v2"})
        self.assertEqual(hopper(text, "c")["process"], {"kind": "path", "location": "/volume1/docker/hopper/dev/m"})
        self.assertIn(("/volume1/docker/hopper/dev/m", "/volume1/docker/hopper/dev/m"), ComposeFile(to_yaml(text)).volumes("c"))
        self.assertIn("is an absolute path", errors(HEAD + "@m = ./m\n#a = (@m)\n$in > #a\n")[0])

    def test_an_organization_given_a_default_in_the_file(self):
        text = HEAD + "<PROCESSORS> = https://example.org/p\n@f = filebot:v1.0\n#a = (@f)\n$in > #a\n"
        self.assertEqual(compiled(text).stack.design.variables, {"PROCESSORS": "https://example.org/p"})
        self.assertIn("HOPPER_PROCESS: ${PROCESSORS:-https://example.org/p}/filebot.git@v1.0\n", to_yaml(text))

    def test_code_inside_a_mounted_share_needs_no_mount_of_its_own(self):
        text = HEAD + "+stash = /volume2/x/_steps/stash.py\n#a = (@move(*) +stash(/data))\n$in > #a > $out\n"
        self.assertEqual(ComposeFile(to_yaml(text)).volumes("a")[2:], [("/volume2/x", "/volume2/x")])

    def test_bindings_add_their_arguments_in_order(self):
        text = HEAD + "@f = filebot:v1\n@g = @f(A \"b c\")\n+j = +cleanup(*.nfo)\n" \
                      "#a = (@g(-x) +j(*.srt) +notify)\n$in > #a\n"
        self.assertEqual(runs(text), "${PROCESSORS}/filebot.git@v1 A 'b c' -x")
        self.assertEqual(yaml.steps_lines(hopper(text)["postprocess"]), "cleanup *.nfo *.srt;\nnotify")

    def test_a_hopper_defined_where_its_first_used(self):
        text = HEAD + "$in > #date(@move(*.jpg {stem}_{mtime}{suffix}) +delete) > $out\n"
        self.assertEqual(hopper(text, "date")["process"], {"kind": "standard", "name": "move", "arguments": ["*.jpg", "{stem}_{mtime}{suffix}"]})
        self.assertEqual(hopper(text, "date")["postprocess"], [{"kind": "standard", "name": "delete"}])

    def test_rules_hopper_would_refuse(self):
        """move's rules and clash's, as hopper reads them: an error at the hopper's line."""
        for text, said in (
                ("#a = (@move(*.jpg {nmae}))\n$in > #a\n", "5:1: #a's rules: '{nmae}': no field {nmae}"),
                ("#a = (@move)\n$in > #a > $out\n$x = $out(x/{nmae})\n#a *.jpg > $x\n", "7: #a's rules: 'x/{nmae}'"),
                ("#a = (@move +clash(*.mkv {stem}{nmu}{suffix}))\n$in > #a\n",
                 "5:1: #a's +clash: '{stem}{nmu}{suffix}': no field {nmu}"),
                ("#a = (@move +clash(*.mkv {stem}{num:02}))\n$in > #a\n", "{num} needs one %d"),
                ("+alt = +clash({stem}{num}{repeat}{suffix})\n#a = (@move +alt)\n$in > #a\n",
                 "one {num} or {repeat} is enough")):
            with self.subTest(text):
                said_now = errors(HEAD + text)
                self.assertEqual(len(said_now), 1, said_now)
                self.assertIn(said, said_now[0])

    def test_clash_is_one_of_hopper_s_own_steps(self):
        text = HEAD + '#a = (@move +clash(*.mkv "{parent}/{stem}{num: - alt%d}{suffix}") +notify)\n$in > #a > $out\n'
        self.assertEqual(compiled(text).said, [])
        self.assertEqual(hopper(text)["postprocess"][0], {"kind": "standard", "name": "clash", "arguments": ["*.mkv", "{parent}/{stem}{num: - alt%d}{suffix}"]})

    def test_a_hopper_may_be_called_web_ui(self):
        compose = ComposeFile(to_yaml(HEAD + "#web-ui = (@move)\n$in > #web-ui\n", web_ui=True))
        self.assertEqual(compose.service_names(), ["web-ui", "web-ui-2"])
        self.assertEqual(compose.environment("web-ui-2")["HOPPER_NAME"], "web-ui")

    def test_the_web_ui_takes_the_next_free_port(self):
        texts = [stack_text("hop/pdf.yaml"), stack_text("hop/tv.yaml").replace('"8380:8380"', '"8381:8380"')]
        self.assertEqual(next_web_port(texts), 8382)
        self.assertEqual(next_web_port([]), 8380)


class WrittenFilesTests(unittest.TestCase):

    def test_the_files_name_their_source_on_their_first_line(self):
        for hop in examples():
            first = hop.with_suffix(".yaml").read_text().splitlines()[0]
            self.assertTrue(re.fullmatch(rf"# written by hop from {re.escape(hop.name)}: .*", first), first)


if __name__ == "__main__":
    unittest.main()
