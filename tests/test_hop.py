"""The .hop language (hop.language): its compiler and its printer.

stacks/hop holds the examples as .hop files, each beside the compose
file it compiles to (written by the compiler, read through by hand). Being in
stacks/, those files are also round-tripped and given to docker compose by
the other tests, like every test stack.
"""
import difflib
import random
import re
import tempfile
import unittest
from pathlib import Path

from helpers import STACKS, stack_text

from hop import blueprint, checks, edits
from hop.compose import ComposeFile
from hop.language import HopError, compile_hop, looks_like_hop
from hop.language.checks import resolved_copy
from hop.language.printer import print_hop
from hop.language.tokens import tokens
from hop.templates import next_web_port
from hop.model import Mount
from hop.translate import read_stack, write_stack
from hopper import config
from hopper.spec import contract

HOP = STACKS / "hop"

# A catalog of processors, as whoever has one (hopper-yard) would answer for short names.
CATALOG = {name: f"http://gitea.home.lan/hopper/{name}.git"
           for name in ("filebot", "ebook", "beets", "envelope", "pdf_printer", "ffmpeg", "czkawka")}


def examples() -> list[Path]:
    return sorted(HOP.glob("*.hop"))


def compiled(text: str, folder: Path | None = HOP, file: str = "test.hop"):
    return compile_hop(text, file, folder, CATALOG.get)


def errors(text: str) -> list[str]:
    """The errors compiling text gives, as line:column: message."""
    try:
        compiled(text)
    except HopError as error:
        return [f"{e.line}" + (f":{e.column}" if e.column else "") + f": {e.message}" for e in error.errors]
    raise AssertionError("it compiled")


def said(text: str, level: str) -> list[str]:
    return [f"{m.line}: {m.message}" for m in compiled(text).mistakes if m.level == level]


# A small stack to put lines after.
HEAD = """\
stack s
$root = /volume2/x
$in   = $root(_in)
$out  = $root(out)
"""


class ExampleTests(unittest.TestCase):

    def test_every_example_compiles_to_the_file_beside_it(self):
        self.assertGreaterEqual(len(examples()), 10)
        for hop in examples():
            with self.subTest(hop.name):
                done = compiled(hop.read_text(), file=hop.name)
                self.assertEqual(done.text, hop.with_suffix(".yaml").read_text())
                self.assertEqual(done.problems, [])

    def test_the_checks_find_nothing_wrong_with_them(self):
        for hop in examples():
            with self.subTest(hop.name):
                self.assertEqual([p.message for p in checks.check_stack(read_stack(
                    hop.with_suffix(".yaml").read_text()))], [])

    def test_reading_the_file_back_gives_the_stack_that_was_built(self):
        for hop in examples():
            with self.subTest(hop.name):
                done = compiled(hop.read_text(), file=hop.name)
                read = read_stack(done.text)
                self.assertEqual([h.name for h in read.hoppers], [h.name for h in done.stack.hoppers])
                for built, back in zip(done.stack.hoppers, read.hoppers):
                    for setting, value in built.settings().items():
                        self.assertTrue(blueprint.same_meaning(setting, value, back.settings()[setting]),
                                        f"{built.name} {setting}: {value!r} became {back.settings()[setting]!r}")
                    self.assertEqual([(m.source, m.target) for m in built.mounts],
                                     [(m.source, m.target) for m in back.mounts])

    def test_shuffled_lines_build_the_same_file(self):
        """Every graph line is a fact, and declarations can go in any order: only
        the hoppers' declarations (the services' order) and glob lines (the
        first match wins) keep their order among themselves."""
        for hop in examples():
            text = hop.read_text()
            expected = compiled(text, file=hop.name).text
            for seed in range(5):
                with self.subTest(hop.name, seed=seed):
                    self.assertEqual(compiled(shuffled(text, seed), file=hop.name).text, expected)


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
        text = compiled((HOP / "media.hop").read_text(), file="media.hop").text
        nas, made = read_stack(stack_text("nas/media.yaml")), read_stack(text)
        self.assertEqual([h.name for h in made.hoppers], [h.name for h in nas.hoppers])
        nas_file, made_file = ComposeFile(stack_text("nas/media.yaml")), ComposeFile(text)
        for old in nas.hoppers:
            new = made.hopper(old.name)
            with self.subTest(old.name):
                uses, now = old.uses(), new.uses()
                for setting in uses:
                    self.assertTrue(blueprint.same_meaning(setting, uses[setting], now.get(setting)),
                                    f"{setting}: {uses[setting]!r} != {now.get(setting)!r}")
                self.assertEqual(sorted((m.source, m.target) for m in old.mounts),
                                 sorted((m.source, m.target) for m in new.mounts))
                own = {name: value for name, value in nas_file.environment(old.service).items()
                       if name not in blueprint.SETTINGS}
                self.assertEqual(own, {name: value for name, value in made_file.environment(new.service).items()
                                       if name not in blueprint.SETTINGS})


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
        self.assertError(HEAD + "#web-ui = (@move)\n$in > #web-ui\n", "already has a service called web-ui")

    def test_names(self):
        self.assertError(HEAD + "$in > #nope\n", "5:7: #nope is never declared")
        self.assertError(HEAD + "#a = (@nope)\n$in > #a\n", "5:7: @nope is never declared")
        self.assertError(HEAD + "#a = (@move +nope)\n$in > #a\n", "5:13: +nope is never declared, and isn't one of hopper's own")
        self.assertError("stack s\n$a = $b(x)\n$b = $a(y)\n#h = (@move)\n$a > #h\n", "bound from itself")
        self.assertEqual(len(errors("stack s\n$a = $b(x)\n$b = $a(y)\n#h = (@move)\n$a > #h\n")), 1)
        self.assertError(HEAD + "@f = nothing\n#a = (@f)\n$in > #a\n",
                         "5:6: nothing: the catalog of processors has no nothing")
        # With no catalog, a short name isn't checked: it's written through ${PROCESSORS}.
        stack = compile_hop(HEAD + "@f = nothing\n#a = (@f)\n$in > #a\n").stack
        self.assertEqual(stack.hopper("a").process, "${PROCESSORS}/nothing.git")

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

    def test_a_required_variable_needs_a_value(self):
        self.assertError("stack s\n<NOPE>\n$r = <NOPE>\n$in = $r(in)\n#a = (@move)\n$in > #a\n",
                         "2: <NOPE> is required, and stack.env gives it no value")

    def test_a_processor_s_folder_with_a_space_is_one_word(self):
        made = compiled(HEAD + '@mine = "/volume2/x/my code"\n#a = (@mine(--fast))\n$in > #a\n').stack.hopper("a")
        self.assertEqual(made.words, ["/volume2/x/my code", "--fast"])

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
        self.assertEqual(compiled(text).stack.hopper("a").process, "move\n{mtime:%Y}/$$5/{name}")      # move's, not compose's

    def test_an_env_file_s_name_is_a_plain_one(self):
        for name in ("*.env", "{a}.env", '"a #b"', "&a"):       # each means something else in YAML
            with self.subTest(name):
                self.assertEqual(errors(f"stack s\nenv {name}\n"),
                                 [f"2:5: {name} can't be an env file's name: letters, digits, spaces and . / _ - + @"])
        for name in ("stack.env", "../shared/home-lab.env", "/volume1/docker/.env", '"my stack.env"'):
            with self.subTest(name):
                self.assertIn(f"env_file: {name.strip(chr(34))} ", compiled(HEAD + f"env {name}\n#a = (@move)\n$in > #a\n").text)


class PreprocessorTests(unittest.TestCase):
    """^: hopper's own preprocessor, its parameters as hopper's settings."""

    def settings(self, hop: str, name: str = "a") -> dict[str, str]:
        """What a hopper is given beyond its shape."""
        environment = ComposeFile(compiled(HEAD + hop).text).environment(name)
        return {key: value for key, value in environment.items() if key not in blueprint.SETTINGS}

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
        self.assertEqual(compiled(HEAD + hop).stack.hopper("a").output, "/volume2/x/out")

    def test_printed_and_read_back_every_setting_is_as_it_was(self):
        for setting, value, printed in (
                ("HOPPER_QUIET_SECONDS", "600", "(^base(--quiet 10m) @move)"),
                ("HOPPER_QUIET_SECONDS", "90", "(^base(--quiet 90s) @move)"),
                ("HOPPER_STALLED_MINUTES", "120", "(^base(--stalled 2h) @move)"),
                ("HOPPER_MAX_FILES", "25", "(^base(--max-files 25) @move)"),
                ("HOPPER_TEMP_PATTERNS", "*.part *.tmp", '(^base(--temp-patterns "*.part *.tmp") @move)'),
                ("HOPPER_QUIET_SECONDS", "0600", "(@move HOPPER_QUIET_SECONDS=0600)"),      # 10m would be 600
                ("HOPPER_MAX_ATTEMPTS", "3", "(@move HOPPER_MAX_ATTEMPTS=3)")):             # not the preprocessor's
            with self.subTest(setting=setting, value=value):
                text = compiled(HEAD + f'#a = (@move {setting}="{value}")\n$in > #a\n').text
                hop = print_hop(read_stack(text), "s.yaml", ComposeFile(text))
                self.assertIn(f"#a = {printed}", hop)
                self.assertEqual(compile_hop(hop, "s.hop", onto=text).text, text)
                self.assertEqual(compiled(hop).text.splitlines()[1:], text.splitlines()[1:])

    def test_taken_out_of_the_hop_its_settings_leave_the_file(self):
        hop = HEAD + "#a = (^base(--quiet 10m) @move)\n$in > #a\n"
        text = compiled(hop).text
        self.assertIn("HOPPER_QUIET_SECONDS", text)
        again = compile_hop(hop.replace("^base(--quiet 10m) ", ""), "s.hop", onto=text).text
        self.assertNotIn("HOPPER_QUIET_SECONDS", again)


class WholeWordTests(unittest.TestCase):
    """@all and @none: a whole command in a word, which hopper takes no arguments after."""

    def test_they_compile_to_hopper_s_words_and_print_back(self):
        for word in ("all", "none"):
            with self.subTest(word):
                text = HEAD + f"#a = (@{word} +delete)\n$in > #a > $out\n"
                done = compiled(text)
                self.assertEqual(done.stack.hopper("a").process, word)
                self.assertEqual(done.mistakes, [])
                printed = print_hop(done.stack, compose=ComposeFile(done.text))
                self.assertIn(f"#a = (@{word} +delete)", printed)
                self.assertEqual(compiled(printed).text, done.text)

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
                self.assertEqual(compiled(other, file=hop.name).text, compiled(one, file=hop.name).text)

    def test_two_spellings_are_still_one_of_each(self):
        self.assertIn("2:1: a .hop file is one stack: it's already called a", errors("stack a\nname b\n"))
        self.assertIn("3:1: the env file is already x.env", errors("name a\nenv x.env\nenvironment y.env\n"))
        self.assertIn("6:16: the stack's default 1> is already $out",
                      errors(HEAD + "#a = (@move)\ndefault > $out 1> $in\n$in > #a\n"))

    def test_errors_use_the_word_that_was_written(self):
        self.assertIn("1:1: name is followed by the stack's name", errors("name\n"))
        self.assertIn("2:1: environment is followed by the env file's name (stack.env)",
                      errors("name a\nenvironment\n"))

    def test_a_file_called_1_is_a_glob_with_a_space_or_quotes(self):
        for line in ("#a 1 > $out", '#a "1"> $out'):
            with self.subTest(line):
                self.assertIn("1 {parent}/{name}", compiled(HEAD + f"#a = (@move)\n$in > #a > $out\n{line}\n")
                              .stack.hopper("a").process)


class ProblemTests(unittest.TestCase):
    """What compiles but is wrong (problems), and what's worth saying (warnings, notes)."""

    def test_a_glob_line_outside_its_hoppers_output(self):
        text = HEAD + "$shots = $root(shots)\n#split = (@move)\n#pdfs = (@move)\n" \
                      "$in > #split\n#split *.pdf | #pdfs > $out\n#split Screenshot* > $shots\n"
        found = said(text, "problem")
        self.assertEqual(len(found), 1)
        self.assertIn("10: #split's rule for Screenshot* goes to $shots, outside its output, where its | "
                      "branches are: nothing reaches $shots", found[0])
        self.assertNotIn("Screenshot", compiled(text).stack.hopper("split").process)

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
        self.assertEqual(compiled(text).stack.hopper("split").process, "move\n*.pdf pdfs/{parent}/{name}")

    def test_a_share_is_the_same_share_however_its_variable_is_written(self):
        stack = compiled(HEAD + "#a = (@move)\n$in > #a > $out\n").stack
        for written in ("${X}", "$X", "${X:?}", "${NOT_SET:-${X}}", "${NOT_SET:-/volume2/x}"):
            with self.subTest(written):
                stack.hopper("a").input = written + "/_in"
                self.assertEqual(resolved_copy(stack, {"X": "/volume2/x"}).hopper("a").input, "/volume2/x/_in")
        # one with no value stays, and the others beside it are filled in all the same
        stack.hopper("a").input = "${BASE:-/volume2}/${NOT_SET:?}/_in"
        self.assertEqual(resolved_copy(stack, {}).hopper("a").input, "/volume2/${NOT_SET:?}/_in")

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
            done = compiled(HEAD + "#a = (@move)\n$in > #a\n", Path(folder))
        self.assertEqual([m.message.split(":")[0] for m in done.mistakes], ["stack.env isn't there yet"])


class PrintingTests(unittest.TestCase):
    """The printer: a stack as .hop, which compiles back to the same file."""

    def test_every_example_prints_as_hop_that_compiles_to_the_same_file(self):
        for hop in examples():
            with self.subTest(hop.name):
                first = compiled(hop.read_text(), file=hop.name)
                printed = print_hop(read_stack(first.text), hop.with_suffix(".yaml").name,
                                    ComposeFile(first.text), env="stack.env")
                again = compiled(printed, file=hop.name)
                self.assertEqual(again.text.splitlines()[1:], first.text.splitlines()[1:], printed)
                self.assertNotIn("not said in hop", printed)

    def edited(self, text: str, was: str = "", now: str = ""):
        """A compose file printed as hop, a piece of that changed, and applied to the file."""
        printed = print_hop(read_stack(text), compose=ComposeFile(text))
        self.assertIn(was, printed)
        return compile_hop(printed.replace(was, now) if was else printed, onto=text)

    def round_trip(self, text: str) -> tuple[str, str]:
        """A compose file printed as hop, and that compiled back onto it: (the hop, the file)."""
        printed = print_hop(read_stack(text), compose=ComposeFile(text))
        return printed, compile_hop(printed, onto=text).text

    def test_a_dollar_in_an_argument_comes_back_as_it_was(self):
        """hop doubles each $ for compose, so the printer has to halve it, or each Apply doubles it again."""
        for parts in ("@run(*.jpg 'A=\"$B\" rembg {file}')", "@move +print(\"$5\")", "@move(*.$x)"):
            with self.subTest(parts):
                file = compiled(HEAD + f"@run = ffmpeg:v1\n+print = print:v1\n#a = ({parts})\n$in > #a > $out\n").text
                self.assertIn("$$", file)
                printed, back = self.round_trip(file)
                self.assertNotIn("$$", printed)
                self.assertEqual(back, file)
                self.assertEqual(compiled(printed).stack.hoppers[0].process, read_stack(file).hoppers[0].process)

    def test_a_compose_variable_in_an_argument_stays_in_the_file(self):
        """hop can't say one: it's named in a comment, and left as it is in the file."""
        file = compiled(HEAD + "@run = ffmpeg:v1\n+p = print:v1\n#a = (@run(x --key KEY) +p(KEY))\n$in > #a\n").text \
            .replace("KEY", "${KEY}")
        printed, back = self.round_trip(file)
        self.assertEqual(back, file)
        for setting in ("HOPPER_PROCESS", "HOPPER_POSTPROCESS"):
            self.assertIn(f"//   a's {setting} names a compose variable: ${{KEY}}", printed)

    ONE = ("services:\n  a:\n    environment:\n      HOPPER_NAME: a\n      HOPPER_INPUT: /volume2/x/in\n"
           "      HOPPER_PROCESS: move\n    volumes:\n      - /volume2/x:/volume2/x\n")
    PIPED = HEAD + "#a = (@move)\n#b = (@move +notify)\n$in > #a | #b > $out\n"

    def one(self, more: str) -> str:
        """ONE, with more in its environment."""
        return self.ONE.replace("      HOPPER_PROCESS: move\n", f"      HOPPER_PROCESS: move\n      {more}\n")

    def test_applied_with_nothing_edited_no_file_changes(self):
        """What hop has no words for stays too: the .hop says what it said before."""
        for title, text in {
                "delete taken off by hand": compiled(self.PIPED).text.replace("notify; delete", "notify"),
                "a fan-in": stack_text("made/fanin.yaml"),
                "no Docker socket": self.ONE,
                "a service with another name": self.ONE.replace("  a:\n", "  movies:\n"),
                "an output in no share": self.one("HOPPER_OUTPUT: /mnt/out"),
                "a rule under it": self.one("HOPPER_OUTPUT: /mnt/out").replace(
                    "PROCESS: move", "PROCESS: move *.pdf a/{parent}/{name}"),
                "a processor hopper can't read": self.ONE.replace("PROCESS: move", "PROCESS: filebot x"),
                "a $ in a folder": self.ONE.replace("x/in", "x/a$$b"),
                "a $ before a variable": self.one('PRICE: "a$$${KEY}"'),
                "a setting with a dot": self.one("foo.bar: 1"),
                "a relative output": self.one("HOPPER_OUTPUT: sorted")}.items():
            with self.subTest(title):
                self.assertEqual(self.edited(text).text, text)

    def test_an_edit_beside_a_compose_variable_leaves_it(self):
        file = compiled(HEAD + "@f = filebot:v1\n+p = print:v1\n#a = (@f(--key KEY --lang en) +p(KEY))\n"
                               "$in > #a\n").text.replace("KEY", "${KEY}")
        for was, now, there, gone in (
                ("--lang en", "--lang de", "--key ${KEY} --lang de", "$$"),
                ("filebot:v1", "filebot:v2", "filebot.git@v2 --key ${KEY} --lang en", "$$"),
                ("+print(", "+notify +print(", "print.git@v1 ${KEY}", "$$"),
                ('--key "${KEY}" ', "", "filebot.git@v1 --lang en", "--key")):
            with self.subTest(now):
                text = self.edited(file, was, now).text
                self.assertIn(there, text)
                self.assertNotIn(gone, text)

    def test_only_a_whole_word_gets_its_variable_back(self):
        file = compiled(HEAD + "@f = filebot:v1\n#a = (@f(KEY one))\n$in > #a\n").text.replace("KEY", "$KEY")
        self.assertIn("filebot.git@v1 $KEY $$KEYS", self.edited(file, "one", '"$KEYS"').text)

    def test_an_edit_that_replaces_what_hop_cant_say_is_a_warning(self):
        kept = compiled(self.PIPED).text.replace("notify; delete", "notify")
        self.assertIn("      HOPPER_POSTPROCESS: notify\n",             # another setting's edit leaves it
                      self.edited(kept, "+notify", "+notify A=1").text)
        done = self.edited(kept, "+notify", "+notify +cleanup")
        self.assertEqual(read_stack(done.text).hopper("b").steps, [["notify"], ["cleanup"], ["delete"]])
        self.assertEqual([m.message for m in done.mistakes if m.level == "warning"],
                         ["#b's HOPPER_POSTPROCESS in the file, `notify`, said something hop can't: "
                          "this edit replaces all of it"])

    def test_a_workspace_set_by_hand_goes_with_its_share(self):
        """A share's name corrected: files move by rename, so a workspace left in the old one wouldn't work."""
        file = self.one("HOPPER_WORKSPACE: /volume2/moovies/.work").replace("volume2/x", "volume2/moovies")
        done = self.edited(file, "/volume2/moovies", "/volume2/movies")
        self.assertNotIn("moovies", done.text)
        self.assertIn("#a's HOPPER_WORKSPACE, /volume2/moovies/.work, was in the share it left: "
                      "it has hopper's own again", [m.message for m in done.mistakes])
        beside = file.replace("/volume2/moovies/.work", ".work")            # beside the input, wherever that is
        self.assertIn("WORKSPACE: .work", self.edited(beside, "/volume2/moovies", "/volume2/movies").text)

    def test_a_relative_output_is_written_out_when_the_input_moves(self):
        text = self.edited(self.one("HOPPER_OUTPUT: sorted"), "$x(in)", "$x(new/in)").text
        self.assertIn("HOPPER_INPUT: /volume2/x/new/in\n", text)
        self.assertIn("HOPPER_OUTPUT: /volume2/x/sorted\n", text)

    def test_the_env_file_s_name_is_quoted_when_it_has_to_be(self):
        printed = print_hop(read_stack(self.ONE), compose=ComposeFile(self.ONE), env="my stack.env")
        self.assertIn('\nenv   "my stack.env"\n', printed)
        self.assertEqual(compile_hop(printed, onto=self.ONE).text, self.ONE)

    def test_every_rule_into_one_hopper_is_printed(self):
        file = compiled(HEAD + "#a = (@move)\n#b = (@move)\n#c = (@move)\n$in > #a\n#a *.pdf | #b > $out\n"
                               "#a *.jpg | #c > $out\n#a *.txt | #b\n").text
        printed, back = self.round_trip(file)
        self.assertEqual([line for line in printed.splitlines() if line.startswith("#a *")],
                         ["#a *.pdf | #b > $x_out 2> $x_unprocessed", "#a *.jpg | #c > $x_out 2> $x_unprocessed",
                          "#a *.txt | #b"])
        self.assertEqual(back, file)

    def test_a_workspace_set_by_hand_stays_in_the_file(self):
        file = compiled(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a | #b > $out\n").text
        by_hand = file.replace("/volume2/x/.hopper/b", "/volume2/x/.work/b")
        self.assertNotEqual(by_hand, file)
        printed, back = self.round_trip(by_hand)
        self.assertEqual(back, by_hand)
        self.assertIn("//   b's HOPPER_WORKSPACE, /volume2/x/.work/b", printed)
        self.assertNotIn("WORKSPACE", self.round_trip(file)[0])                 # hop's own needs no note

    def test_folders_in_no_share_are_said(self):
        file = compiled(HEAD + "#a = (@move)\n$in > #a > $out 2> $root\n#a *.pdf > $out\n").text \
            .replace("OUTPUT: /volume2/x/out", "OUTPUT: /mnt/out").replace("UNPROCESSED: /volume2/x", "UNPROCESSED: /mnt/un")
        printed, back = self.round_trip(file)
        self.assertEqual(back, file)
        self.assertNotIn("None", printed)
        for said in ("a's output, /mnt/out, in no share", "a's unprocessed folder, /mnt/un, in no share"):
            self.assertIn(f"//   {said}", printed)

    def test_a_word_hop_would_misread_is_quoted(self):
        for word in ("a{b", "[x", "}{", "it's", "a b"):
            with self.subTest(word):
                file = compiled(HEAD + f'@f = ffmpeg:v1\n#a = (@f("{word}"))\n$in > #a\n').text
                self.assertEqual(self.round_trip(file)[1], file)

    def test_a_hop_file_is_told_from_a_compose_file_by_its_first_line(self):
        self.assertTrue(looks_like_hop("// notes\n\nstack media\n"))
        self.assertTrue(looks_like_hop("name media\nenvironment stack.env\n"))
        self.assertTrue(looks_like_hop("stack media // films and shows\n"))
        self.assertFalse(looks_like_hop("# a compose file\nname: media\nservices: {}\n"))
        self.assertFalse(looks_like_hop("name : media\nservices: {}\n"))
        self.assertFalse(looks_like_hop("stacks: x\n"))
        self.assertFalse(looks_like_hop(""))

    def test_a_stack_printed_and_compiled_onto_its_file_is_the_same_file(self):
        """The hop tab's Edit, applied with nothing changed, changes nothing: every
        test stack hop can say whole (no "not said in hop" comment), hand-written
        ones included (relative folders, folded values, comments)."""
        tried = 0
        for path in sorted(STACKS.rglob("*.yaml")):
            text = path.read_text()
            try:
                stack = read_stack(text, str(path))
                printed = print_hop(stack, path.name, ComposeFile(text)) if stack.hoppers else None
            except Exception:
                continue                                        # not a stack hop prints
            if printed is None or "not said in hop" in printed:
                continue
            with self.subTest(path=str(path.relative_to(STACKS))):
                try:
                    again = compile_hop(printed, path.with_suffix(".hop").name, None, CATALOG.get, onto=text)
                except HopError as error:
                    if "catalog" in error.errors[0].message or "can't feed" in error.errors[0].message:
                        continue
                    raise
                self.assertEqual(again.text, text)
                tried += 1
        self.assertGreater(tried, 12)

    def test_an_edit_in_hop_changes_only_what_it_says(self):
        text = (STACKS / "nas" / "media.yaml").read_text()
        printed = print_hop(read_stack(text), "media.yaml", ComposeFile(text))
        edited = printed.replace('TheMovieDB', 'TheMovieDB --lang de', 1)
        again = compile_hop(edited, "media.hop", None, CATALOG.get, onto=text).text
        before, after = read_stack(text), read_stack(again)
        changed = [(h.name, setting) for h, g in zip(before.hoppers, after.hoppers)
                   for setting, value in h.settings().items() if g.settings()[setting] != value]
        self.assertEqual(changed, [("movies", "HOPPER_PROCESS")])       # one value, nothing else
        self.assertIn("TheMovieDB --lang de", after.hopper("movies").process)
        # the rest of the file, comments and all, as it was
        rest = [line for line in difflib.ndiff(text.splitlines(), again.splitlines()) if line[:1] in "+-"]
        self.assertTrue(all("HOPPER_PROCESS" in line or line.startswith("-   ") for line in rest), rest)

    def test_moves_own_globs_stay_its_arguments(self):
        """A last rule with no destination (`move *`) prints as @move(*), not as a glob
        line, which would compile to `* {parent}/{name}`."""
        for text in (HEAD + "#a = (@move(*))\n$in > #a > $out\n",
                     HEAD + "$keep = $out(keep)\n#a = (@move(*.txt *.md))\n$in > #a > $out\n#a *.jpg > $keep\n"):
            with self.subTest(text.splitlines()[-1]):
                first = compiled(text)
                printed = print_hop(read_stack(first.text), "s.yaml", ComposeFile(first.text))
                self.assertEqual(compiled(printed).text.splitlines()[1:], first.text.splitlines()[1:], printed)
        self.assertIn("#a = (@move(*.txt *.md))", printed)
        self.assertIn("#a *.jpg > $x_out_keep", printed)

    def test_names_are_made_the_same_way_every_time(self):
        text = stack_text("nas/media.yaml")
        printed = print_hop(read_stack(text), "media.yaml", ComposeFile(text))
        self.assertEqual(printed, print_hop(read_stack(text), "media.yaml", ComposeFile(text)))
        self.assertIn("$movies_download = $movies(_download)", printed)
        self.assertIn("+calibre_add = calibre-add", printed)           # ${POSTPROCESSORS}/calibre-add.git
        self.assertIn("@filebot = filebot", printed)                   # ${PROCESSORS}/filebot.git
        literal = text.replace("${PROCESSORS}/filebot.git", "http://gitea.home.lan/hopper/filebot.git@v1")
        self.assertIn("@filebot = http://gitea.home.lan/hopper/filebot.git@v1",
                      print_hop(read_stack(literal), "media.yaml", ComposeFile(literal)))
        self.assertIn('#movies = (@filebot(TheMovieDB "{ny} {vf}" --file-filter "f.video && minutes >= 3" '
                      "-non-strict) +cleanup +notify +jellyfin CLEANUP_PATTERNS=", printed)
        self.assertIn("$movies_download > #movies > $movies_sorted 2> $movies_unsorted", printed)

    def test_what_hop_cant_say_is_named(self):
        text = stack_text("made/fanin.yaml")
        printed = print_hop(read_stack(text), "fanin.yaml", ComposeFile(text))
        self.assertIn("// not said in hop", printed)
        self.assertIn("#encode feeds movies too: hop names a folder for several hoppers to fill", printed)
        self.assertNotIn(".hopperstack", printed.split("// not said")[0])


class WritingTests(unittest.TestCase):

    def test_an_argument_reaches_hopper_as_written(self):
        """Four layers of quoting: .hop's, hopper's split, YAML, compose's $."""
        text = HEAD + "@m = /modules/m\n+stash = /steps/stash.py\n" \
                      "#a = (@m(\"it's $5 {n}\" plain) EXTRA=\"a $b\" +stash(\"x y\"))\n$in > #a\n"
        environment = ComposeFile(compiled(text).text).environment("a")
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
        stack = compiled(text).stack
        self.assertEqual(stack.hopper("a").process, "${PROCESSORS}/filebot.git@v1.0")
        self.assertEqual(stack.hopper("a").postprocess, "${POSTPROCESSORS}/print.git@v1")
        self.assertEqual((stack.hopper("b").process, stack.hopper("b").runs), ("https://example.org/x.git@v2", "repo"))
        c = stack.hopper("c")
        self.assertEqual((c.process, c.runs), ("/volume1/docker/hopper/dev/m", "folder"))
        self.assertIn(Mount("/volume1/docker/hopper/dev/m", "/volume1/docker/hopper/dev/m"), c.mounts)
        self.assertNotIn("/volume1/docker/hopper/dev/m", [str(share.path) for share in c.shares])
        self.assertIn("is an absolute path", errors(HEAD + "@m = ./m\n#a = (@m)\n$in > #a\n")[0])

    def test_an_organization_given_a_default_in_the_file(self):
        text = HEAD + "<PROCESSORS> = https://example.org/p\n@f = filebot:v1.0\n#a = (@f)\n$in > #a\n"
        self.assertEqual(compiled(text).stack.hopper("a").process,
                         "${PROCESSORS:-https://example.org/p}/filebot.git@v1.0")

    def test_an_organization_the_env_file_doesnt_give(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "stack.env").write_text("PUID=1026\nPGID=100\n")
            with self.assertRaises(HopError) as raised:
                compiled(HEAD + "+p = print:v1\n#a = (@move +p)\n$in > #a\n", Path(folder))
        self.assertIn("written through ${POSTPROCESSORS}, and stack.env gives it no value",
                      raised.exception.errors[0].message)

    def test_code_inside_a_mounted_share_needs_no_mount_of_its_own(self):
        text = HEAD + "+stash = /volume2/x/_steps/stash.py\n#a = (@move(*) +stash(/data))\n$in > #a > $out\n"
        mounts = compiled(text).stack.hopper("a").mounts
        self.assertIn(Mount("/volume2/x", "/volume2/x"), mounts)
        self.assertNotIn(Mount("/volume2/x/_steps/stash.py", "/volume2/x/_steps/stash.py"), mounts)

    def test_bindings_add_their_arguments_in_order(self):
        text = HEAD + "@f = filebot:v1\n@g = @f(A \"b c\")\n+j = +cleanup(*.nfo)\n" \
                      "#a = (@g(-x) +j(*.srt) +notify)\n$in > #a\n"
        hopper = compiled(text).stack.hopper("a")
        self.assertEqual(hopper.arguments, ["A", "b c", "-x"])
        self.assertEqual(hopper.steps, [["cleanup", "*.nfo", "*.srt"], ["notify"]])

    def test_a_hopper_defined_where_its_first_used(self):
        text = HEAD + "$in > #date(@move(*.jpg {stem}_{mtime}{suffix}) +delete) > $out\n"
        hopper = compiled(text).stack.hopper("date")
        self.assertEqual(hopper.words, ["move", "*.jpg", "{stem}_{mtime}{suffix}"])
        self.assertEqual(hopper.steps, [["delete"]])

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
        done = compiled(text)
        self.assertEqual(done.mistakes, [])
        self.assertEqual(done.stack.hopper("a").steps,
                         [["clash", "*.mkv", "{parent}/{stem}{num: - alt%d}{suffix}"], ["notify"]])
        printed = print_hop(done.stack, compose=ComposeFile(done.text))
        self.assertEqual(compiled(printed).text, done.text)

    def test_the_web_ui_takes_the_next_free_port(self):
        texts = [stack_text("hop/pdf.yaml"), stack_text("hop/tv.yaml").replace('"8380:8380"', '"8381:8380"')]
        self.assertEqual(next_web_port(texts), 8382)
        self.assertEqual(next_web_port([]), 8380)


class AsidePipeTests(unittest.TestCase):
    """2| as hopper-yard builds it: edits.connect_aside, and the one case of
    setting aside into the yard that checks.namespaces allows."""

    def test_connect_aside(self):
        stack = edits.new_stack("tv", "tv.yaml")
        edits.add_hopper(stack, "tv", "/volume2/tv", input="/volume2/tv/_download", output="/volume2/tv/sorted")
        edits.add_hopper(stack, "anime", "/volume2/tv", output="/volume2/tv/sorted",
                         unprocessed="/volume2/tv/_unsorted")
        self.assertEqual(edits.connect_aside(stack, "tv", "anime"),
                         "anime deletes what it takes")
        tv, anime = stack.hopper("tv"), stack.hopper("anime")
        self.assertEqual(tv.unprocessed, "/volume2/tv/.hopperstack/tv/anime")
        self.assertEqual(anime.input, tv.unprocessed)
        self.assertEqual(anime.workspace, "/volume2/tv/.hopper/anime")
        self.assertEqual(checks.check_stack(read_stack(write_stack(stack))), [])

    def test_setting_aside_into_any_other_chain_folder_is_still_a_problem(self):
        stack = read_stack(stack_text("hop/tv-aside.yaml"))
        stack.hopper("tv").unprocessed = "${TV:-/volume2/tv}/.hopperstack/tv-aside/x"
        self.assertTrue(any("sets files aside inside .hopperstack" in p.message for p in checks.check_stack(stack)))


class WrittenFilesTests(unittest.TestCase):

    def test_the_files_name_their_source_on_their_first_line(self):
        for hop in examples():
            first = hop.with_suffix(".yaml").read_text().splitlines()[0]
            self.assertTrue(re.fullmatch(rf"# written by hop from {re.escape(hop.name)}: .*", first), first)


class MountsFollowTests(unittest.TestCase):
    """The hop tab's Edit on a file that's there: a hopper's share follows its
    folders (a misspelled share, corrected), and a mount added by hand stays."""

    HOP = ("stack lab\n\n$share = /volume2/{share}\n$in = $share(_download)\n$out = $share(sorted)\n"
           "#movies = (@move)\n$in > #movies > $out\n")

    def volumes(self, text):
        return ComposeFile(text).volumes("movies")

    def test_a_corrected_share_replaces_the_misspelled_one_where_it_was(self):
        wrong = compile_hop(self.HOP.format(share="moovies"), "lab.hop").text
        self.assertIn(("/volume2/moovies", "/volume2/moovies"), self.volumes(wrong))
        right = compile_hop(self.HOP.format(share="movies"), "lab.hop", onto=wrong).text
        before, after = self.volumes(wrong), self.volumes(right)
        at = before.index(("/volume2/moovies", "/volume2/moovies"))
        self.assertEqual(after[at], ("/volume2/movies", "/volume2/movies"))
        self.assertEqual(len(after), len(before))
        self.assertNotIn("moovies", right)

    def test_a_mount_added_by_hand_stays(self):
        wrong = compile_hop(self.HOP.format(share="moovies"), "lab.hop").text
        compose = ComposeFile(wrong)
        compose.add_volume("movies", "/volume1/docker/extra:/volume1/docker/extra")
        right = compile_hop(self.HOP.format(share="movies"), "lab.hop", onto=compose.text()).text
        self.assertIn(("/volume1/docker/extra", "/volume1/docker/extra"), self.volumes(right))
        self.assertIn(("/volume2/movies", "/volume2/movies"), self.volumes(right))

    def test_unchanged_the_file_comes_back_as_it_was(self):
        text = compile_hop(self.HOP.format(share="movies"), "lab.hop").text
        self.assertEqual(compile_hop(self.HOP.format(share="movies"), "lab.hop", onto=text).text, text)


if __name__ == "__main__":
    unittest.main()
