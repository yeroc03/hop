"""The printer (hop.language.printer): a stack as .hop, which compiles back to the same stack."""
import unittest

from helpers import HEAD, STACKS, compiled, examples, stack_files, stack_text, to_yaml

from hop import formats, yaml
from hop.language import HopError, compile_hop, looks_like_hop
from hop.language.printer import names_in, print_hop
from hopper.spec import design

ONE = ("services:\n  a:\n    environment:\n      HOPPER_NAME: a\n      HOPPER_INPUT: /volume2/x/in\n"
       "      HOPPER_PROCESS: move\n    volumes:\n      - /volume2/x:/volume2/x\n")


def one(more: str) -> str:
    """ONE, with more in its environment."""
    return ONE.replace("      HOPPER_PROCESS: move\n", f"      HOPPER_PROCESS: move\n      {more}\n")


def printed(file: str) -> str:
    """A compose file as hop."""
    return print_hop(yaml.read(file).design)


def round_trip(file: str) -> tuple[str, str]:
    """A compose file printed as hop, and that put back into it: (the hop, the file)."""
    hop = printed(file)
    return hop, to_yaml(hop, onto=file)


class PrintingTests(unittest.TestCase):

    def test_every_example_prints_as_hop_that_compiles_to_the_same_file(self):
        for hop in examples():
            with self.subTest(hop.name):
                file = to_yaml(hop.read_text())
                again = printed(file)
                self.assertEqual(to_yaml(again), file, again)
                self.assertNotIn("not said in hop", again)

    def test_put_back_with_nothing_changed_every_file_is_as_it_was(self):
        """What hop has no words for stays too: the .hop says what it said before."""
        for path in stack_files():
            with self.subTest(str(path.relative_to(STACKS))):
                text = path.read_text()
                try:
                    back = to_yaml(printed(text), onto=text)
                except HopError:
                    self.assertIn(path.name, ("broken.yaml", "compose.yaml"))       # two steps of one name, a chain by hand
                    continue
                self.assertEqual(back, text)

    def test_and_so_is_what_somebody_wrote_by_hand(self):
        piped = to_yaml(HEAD + "#a = (@move)\n#b = (@move +notify)\n$in > #a | #b > $out\n")
        for title, text in {
                "delete taken off by hand": piped.replace("notify; delete", "notify"),
                "no Docker socket": ONE,
                "a service with another name": ONE.replace("  a:\n", "  movies:\n"),
                "an output in no share": one("HOPPER_OUTPUT: /mnt/out"),
                "a rule under it": one("HOPPER_OUTPUT: /mnt/out").replace("PROCESS: move", "PROCESS: move *.pdf a/{parent}/{name}"),
                "a processor hopper can't read": ONE.replace("PROCESS: move", "PROCESS: filebot x"),
                "a $ in a folder": ONE.replace("x/in", "x/a$$b"),
                "a $ before a variable": one('PRICE: "a$$${KEY}"'),
                "a setting with a dot": one("foo.bar: 1"),
                "a relative output": one("HOPPER_OUTPUT: sorted"),
                "a variable where hop counts": one("HOPPER_MAX_FILES: ${MANY:-5}"),
                "an unfinished one": ONE.replace("      HOPPER_INPUT: /volume2/x/in\n", "      HOPPER_OUTPUT: /volume2/x/out\n")}.items():
            with self.subTest(title):
                self.assertEqual(round_trip(text)[1], text)

    def test_a_dollar_in_an_argument_comes_back_as_it_was(self):
        """A compose file has two for each of hop's."""
        for parts in ("@run(*.jpg 'A=\"$B\" rembg {file}')", "@move +print(\"$5\")", "@move(*.$x)"):
            with self.subTest(parts):
                file = to_yaml(HEAD + f"@run = ffmpeg:v1\n+print = print:v1\n#a = ({parts})\n$in > #a > $out\n")
                self.assertIn("$$", file)
                hop, back = round_trip(file)
                self.assertNotIn("$$", hop)
                self.assertEqual(back, file)
                self.assertEqual(to_yaml(hop), file)

    def test_a_dollar_in_a_folder_is_two(self):
        text = "stack s\n<B> = /volume2/a$$b\n$r = <B>\n$i = $r(x$$y)\n$o = $r(d$$/{mtime:%Y}/$5/{name})\n#a = (@move)\n$i > #a > $o\n"
        self.assertEqual(compile_hop(printed(to_yaml(text))).design.variables, {"B": "/volume2/a$b"})
        self.assertEqual(to_yaml(printed(to_yaml(text))), to_yaml(text))

    def test_a_compose_variable_is_declared_and_said(self):
        file = to_yaml(HEAD + "@run = ffmpeg:v1\n+p = print:v1\n#a = (@run(x --key KEY) +p(KEY) LANG=KEY)\n$in > #a\n").replace("KEY", "${KEY}")
        hop, back = round_trip(file)
        self.assertEqual(back, file)
        self.assertIn("\nvar <KEY>\n", hop)
        self.assertIn('#a = (@ffmpeg(x --key "${KEY}") +print("${KEY}") LANG="${KEY}")\n', hop)
        self.assertEqual(design.resolve(compile_hop(hop).design, {"PROCESSORS": "http://p", "POSTPROCESSORS": "http://p", "KEY": "k"}).hoppers[0].process.arguments,
                         ("x", "--key", "k"))

    def test_the_env_file_s_name_is_quoted_when_it_has_to_be(self):
        named = ONE.replace("    environment:\n", "    env_file: my stack.env\n    environment:\n")
        self.assertIn('\nenv   "my stack.env"\n', printed(named))
        self.assertEqual(round_trip(named)[1], named)

    def test_every_rule_into_one_hopper_is_printed(self):
        hop, back = round_trip(file := to_yaml(HEAD + "#a = (@move)\n#b = (@move)\n#c = (@move)\n$in > #a\n#a *.pdf | #b > $out\n"
                                                      "#a *.jpg | #c > $out\n#a *.txt | #b\n"))
        self.assertEqual([line for line in hop.splitlines() if line.startswith("#a *")],
                         ["#a *.pdf | #b > $x_out 2> $x_unprocessed", "#a *.jpg | #c > $x_out 2> $x_unprocessed", "#a *.txt | #b"])
        self.assertEqual(back, file)

    def test_a_word_hop_would_misread_is_quoted(self):
        for word in ("a{b", "[x", "}{", "it's", "a b"):
            with self.subTest(word):
                file = to_yaml(HEAD + f'@f = ffmpeg:v1\n#a = (@f("{word}"))\n$in > #a\n')
                self.assertEqual(round_trip(file)[1], file)

    def test_every_setting_is_as_it_was(self):
        for setting, value, said in (
                ("HOPPER_QUIET_SECONDS", "600", "(^base(--quiet 10m) @move)"),
                ("HOPPER_QUIET_SECONDS", "90", "(^base(--quiet 90s) @move)"),
                ("HOPPER_STALLED_MINUTES", "120", "(^base(--stalled 2h) @move)"),
                ("HOPPER_MAX_FILES", "25", "(^base(--max-files 25) @move)"),
                ("HOPPER_TEMP_PATTERNS", "*.part *.tmp", '(^base(--temp-patterns "*.part *.tmp") @move)'),
                ("HOPPER_MAX_ATTEMPTS", "3", "(@move HOPPER_MAX_ATTEMPTS=3)")):             # not the preprocessor's
            with self.subTest(setting=setting, value=value):
                file = to_yaml(HEAD + f'#a = (@move {setting}="{value}")\n$in > #a\n')
                hop, back = round_trip(file)
                self.assertIn(f"#a = {said}", hop)
                self.assertEqual((back, to_yaml(hop)), (file, file))

    def test_a_whole_command_in_a_word(self):
        for word in ("all", "none"):
            hop, back = round_trip(file := to_yaml(HEAD + f"#a = (@{word} +delete)\n$in > #a > $out\n"))
            self.assertIn(f"#a = (@{word} +delete)", hop)
            self.assertEqual(back, file)

    def test_moves_own_globs_stay_its_arguments(self):
        """A last rule with no destination (`move *`) prints as @move(*), not as a glob line, which would compile to
        `* {parent}/{name}`."""
        for text in (HEAD + "#a = (@move(*))\n$in > #a > $out\n",
                     HEAD + "$keep = $out(keep)\n#a = (@move(*.txt *.md))\n$in > #a > $out\n#a *.jpg > $keep\n"):
            with self.subTest(text.splitlines()[-1]):
                hop = printed(to_yaml(text))
                self.assertEqual(to_yaml(hop), to_yaml(text), hop)
        self.assertIn("#a = (@move(*.txt *.md))", hop)
        self.assertIn("#a *.jpg > $x_out_keep", hop)

    def test_names_are_made_the_same_way_every_time(self):
        text = stack_text("nas/media.yaml")
        hop = printed(text)
        self.assertEqual(hop, printed(text))
        self.assertIn("$movies_download = $movies(_download)", hop)
        self.assertIn("+calibre_add = calibre-add", hop)           # ${POSTPROCESSORS}/calibre-add.git
        self.assertIn("@filebot = filebot", hop)                   # ${PROCESSORS}/filebot.git
        literal = text.replace("${PROCESSORS}/filebot.git", "http://gitea.home.lan/hopper/filebot.git@v1")
        self.assertIn("@filebot = http://gitea.home.lan/hopper/filebot.git:v1", printed(literal))
        self.assertIn('#movies = (@filebot(TheMovieDB "{ny} {vf}" --file-filter "f.video && minutes >= 3" '
                      "-non-strict) +cleanup +notify +jellyfin CLEANUP_PATTERNS=", hop)
        self.assertIn("$movies_download > #movies > $movies_sorted 2> $movies_unsorted", hop)

    def test_a_folder_nothing_uses(self):
        text = HEAD + "$later = $root(later)\n#a = (@move)\n$in > #a > $out\n"
        self.assertIn("$x_later = $x(later)\n", printed(to_yaml(text)))
        self.assertEqual(compile_hop(printed(to_yaml(text))).design.unattached_folders, ("/volume2/x/later",))

    def test_a_hop_file_is_told_from_a_compose_file_by_its_first_line(self):
        self.assertTrue(looks_like_hop("// notes\n\nstack media\n"))
        self.assertTrue(looks_like_hop("name media\nenvironment stack.env\n"))
        self.assertTrue(looks_like_hop("stack media // films and shows\n"))
        self.assertFalse(looks_like_hop("# a compose file\nname: media\nservices: {}\n"))
        self.assertFalse(looks_like_hop("name : media\nservices: {}\n"))
        self.assertFalse(looks_like_hop("stacks: x\n"))
        self.assertFalse(looks_like_hop(""))


class UnsaidTests(unittest.TestCase):
    """What hop has no words for is named at the end, in a comment."""

    def unsaid(self, file: str) -> list[str]:
        hop = printed(file)
        self.assertNotIn(".hopperstack", hop.split("// not said")[0])
        return [line.removeprefix("//   ") for line in hop.partition("// not said in hop:\n")[2].splitlines()]

    def test_a_fan_in(self):
        self.assertEqual(self.unsaid(stack_text("made/fanin.yaml")),
                         ["movies keeps what it takes from its chain folder (no delete): hop's | and 2| always delete",
                          "#encode feeds movies too: hop names a folder for several hoppers to fill"])

    def test_a_workspace_set_by_hand(self):
        file = to_yaml(HEAD + "#a = (@move)\n#b = (@move)\n$in > #a | #b > $out\n")
        self.assertEqual(self.unsaid(file), [])                                 # hop's own needs no note
        self.assertEqual(self.unsaid(file.replace("/volume2/x/.hopper/b", "/volume2/x/.work/b")), ["b's HOPPER_WORKSPACE, /volume2/x/.work/b"])

    def test_its_container(self):
        file = ONE.replace("    environment:\n", "    mem_limit: 2g\n    labels: [a=b]\n    environment:\n")
        self.assertEqual(self.unsaid(file), ["a's container: mem_limit, labels"])

    def test_what_isn_t_even_in_the_stack(self):
        found = yaml.read(one("ODD: ${X:+y}"))
        hop = print_hop(found.design, unsaid=[problem.message for problem in found.unsayable])
        self.assertIn("//   a: ODD: ${X:+y} is one thing when X has a value", hop)

    def test_a_setting(self):
        for more, said in (("PUID: 1000", "a's PUID, which hop leaves to the env file"), ("foo.bar: 1", "a's foo.bar, which hop can't write"),
                           ("HOPPER_MAX_FILES: ${MANY:-5}", "a's HOPPER_MAX_FILES, which hop can't write")):
            self.assertEqual(self.unsaid(one(more)), [said])


class NamesTests(unittest.TestCase):
    """Printed over a .hop that's there, its names are kept."""
    HOP = ("stack lab\nenv stack.env\n\n<LAB> = /volume2/lab\n$share = <LAB>\n$new = $share(_download)\n$done = $share(sorted)\n"
           "$bin = $share(_unsorted)\n@tagger = ffmpeg:v1\n@quick = @tagger(-x)\n+say = print:v1\n"
           "#a = (@quick +say)\n$new > #a > $done 2> $bin\n")

    def onto(self, stack: str, hop: str) -> str:
        return formats.write(compiled(stack), formats.HOP, hop)[0]

    def test_what_says_the_same_is_left_as_it_is(self):
        self.assertEqual(self.onto(self.HOP, self.HOP), self.HOP)
        commented = "// mine\n" + self.HOP
        self.assertEqual(self.onto(self.HOP, commented), commented)
        there = yaml.read(to_yaml(self.HOP)).design                                 # from the compose file it made, too
        self.assertEqual(formats.hop_onto(formats.Stack(there), commented, ""), commented)

    def test_changed_it_has_its_names(self):
        changed = self.onto(self.HOP.replace("(sorted)", "(sorted/new)").replace("+say)", "+say +cleanup)"), self.HOP)
        for line in ("$share = <LAB>", "$new = $share(_download)", "$bin = $share(_unsorted)", "@tagger = ffmpeg:v1", "+say = print:v1",
                     "#a = (@tagger(-x) +say +cleanup)", "$share_sorted_new = $share(sorted/new)", "$new > #a > $share_sorted_new 2> $bin"):
            self.assertIn(line + "\n", changed)

    def test_a_new_name_is_none_of_them(self):
        """It would have been called $root_new, which another folder is."""
        there = "stack s\n$root = /volume2/x\n$root_new = $root(a)\n#a = (@move)\n$root_new > #a\n"
        changed = self.onto(there + "$b = $root(new)\n#a > $b\n", there)
        self.assertIn("$root_new_2 = $root(new)\n", changed)
        self.assertIn("$root_new > #a > $root_new_2\n", changed)

    def test_one_that_can_t_be_read_has_none(self):
        self.assertEqual(names_in("stack s\n#a = (").folders, {})
        self.assertIn("stack lab\n", self.onto(self.HOP, "nonsense"))

    def test_the_examples_names(self):
        for path in examples():
            with self.subTest(path.name):
                text = path.read_text()
                stack = compile_hop(text).design
                again = print_hop(stack, names=names_in(text))
                self.assertEqual(compile_hop(again).design, stack, again)
                self.assertLessEqual(set(names_in(again).folders.values()), set(names_in(text).folders.values()))


if __name__ == "__main__":
    unittest.main()
