"""merge: an edit made in a .hop or a .json, put into the compose file that's there."""
import contextlib
import difflib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import HEAD, STACKS, TESTS, changed_lines, compiled, stack_files, stack_text, to_yaml
from test_printer import ONE, one, printed

from hop import formats, yaml
from hop.compose import ComposeFile
from hop.language.mistakes import Mistake

PIPED = HEAD + "#a = (@move)\n#b = (@move +notify)\n$in > #a | #b > $out\n"


def edited(file: str, was: str, now: str) -> tuple[str, list[str]]:
    """A compose file printed as hop, a piece of that changed, and put into the file: (the file, what's said)."""
    hop = printed(file)
    assert was in hop, hop
    text, said = formats.write(compiled(hop.replace(was, now), None), formats.COMPOSE, file)
    return text, [mistake.message for mistake in said]


class HopTests(unittest.TestCase):

    def test_only_what_it_says_is_changed(self):
        text = stack_text("nas/media.yaml")
        after, said = edited(text, "TheMovieDB", "TheMovieDB --lang de")
        before, now = ({item["name"]: item for item in yaml.read(one).design.hoppers} for one in (text, after))
        self.assertEqual([name for name in before if before[name] != now[name]], ["movies"])
        self.assertEqual(now["movies"]["process"]["arguments"][:3], ["TheMovieDB", "--lang", "de"])
        self.assertEqual({**now["movies"], "process": before["movies"]["process"]}, before["movies"])       # one value, nothing else
        lines = [line for line in difflib.ndiff(text.splitlines(), after.splitlines()) if line[:1] in "+-"]
        self.assertTrue(all("HOPPER_PROCESS" in line or line.startswith("-   ") for line in lines), lines)
        self.assertEqual(said, [])

    def test_beside_a_compose_variable(self):
        file = to_yaml(HEAD + "@f = filebot:v1\n+p = print:v1\n#a = (@f(--key KEY --lang en) +p(KEY))\n$in > #a\n").replace("KEY", "${KEY}")
        for was, now, there, gone in (
                ("--lang en", "--lang de", "--key ${KEY} --lang de", "$$"),
                ("filebot:v1", "filebot:v2", "filebot.git@v2 --key ${KEY} --lang en", "$$"),
                ("+print(", "+notify +print(", "print.git@v1 ${KEY}", "$$"),
                ('--key "${KEY}" ', "", "filebot.git@v1 --lang en", "--key")):
            with self.subTest(now):
                text, _ = edited(file, was, now)
                self.assertIn(there, text)
                self.assertNotIn(gone, text)

    def test_a_dollar_beside_one(self):
        file = to_yaml(HEAD + "@f = filebot:v1\n#a = (@f(KEY one))\n$in > #a\n").replace("KEY", "$KEY")
        self.assertIn("filebot.git@v1 ${KEY} $$KEYS", edited(file, "one", '"$KEYS"')[0])

    def test_what_hop_cant_say_is_kept_or_said_to_go(self):
        kept = to_yaml(PIPED).replace("notify; delete", "notify")
        self.assertIn("      HOPPER_POSTPROCESS: notify\n", edited(kept, "+notify", "+notify A=1")[0])       # another setting's edit leaves it
        text, said = edited(kept, "+notify", "+notify +cleanup")
        self.assertIn("notify;\n        cleanup;\n        delete\n", text)
        self.assertEqual(said, ["#b's HOPPER_POSTPROCESS in the file, `notify`, said something hop can't: this edit replaces all of it"])

    def test_a_workspace_set_by_hand_goes_with_its_share(self):
        """A share's name corrected: files move by rename, so a workspace left in the old one wouldn't work."""
        file = one("HOPPER_WORKSPACE: /volume2/moovies/.work").replace("volume2/x", "volume2/moovies")
        text, said = edited(file, "/volume2/moovies", "/volume2/movies")
        self.assertNotIn("moovies", text)
        self.assertIn("#a's HOPPER_WORKSPACE, /volume2/moovies/.work, was in the share it left: it has hopper's own again", said)
        beside = file.replace("/volume2/moovies/.work", ".work")            # beside the input, wherever that is
        self.assertIn("WORKSPACE: .work", edited(beside, "/volume2/moovies", "/volume2/movies")[0])
        elsewhere = edited(file, "(in)", "(new/in)")
        self.assertEqual(changed_lines(file, elsewhere[0]), (["      HOPPER_INPUT: /volume2/moovies/in"], ["      HOPPER_INPUT: /volume2/moovies/new/in"]))

    def test_a_relative_output_is_written_out_when_the_input_moves(self):
        text, _ = edited(one("HOPPER_OUTPUT: sorted"), "$x(in)", "$x(new/in)")
        self.assertIn("HOPPER_INPUT: /volume2/x/new/in\n", text)
        self.assertIn("HOPPER_OUTPUT: /volume2/x/sorted\n", text)

    def test_what_hop_fills_in_isn_t_an_edit(self):
        """It has a hopper between two shares set aside on its output's side; the file says something else."""
        file = one("HOPPER_OUTPUT: /mnt/out")
        text, _ = edited(file, "(@move)", "(@move +notify)")
        self.assertEqual(changed_lines(file, text), ([], ["      HOPPER_POSTPROCESS: notify"]))

    def test_a_hopper_gone_and_a_hopper_more(self):
        file = to_yaml(PIPED).replace("    restart: unless-stopped\n", "    restart: unless-stopped\n    mem_limit: 1g\n")
        text, _ = edited(file, "// graph", "#c = (@move)\n$other = /volume2/other\n$other > #c")
        self.assertEqual(ComposeFile(text).service_names(), ["a", "b", "c"])
        self.assertEqual(changed_lines(file, text)[0], [])
        self.assertEqual(to_yaml(PIPED, onto=text), file)

    def test_a_share_corrected_and_a_mount_added_by_hand(self):
        def hop(share):
            return HEAD.replace("volume2/x", f"volume2/{share}") + "#a = (@move)\n$in > #a > $out\n"
        wrong = ComposeFile(to_yaml(hop("moovies")))
        wrong.add_volume("a", "/volume1/docker/extra:/volume1/docker/extra")
        right = to_yaml(hop("movies"), onto=wrong.text())
        self.assertEqual([source for source, _ in ComposeFile(right).volumes("a")],
                         [source.replace("moovies", "movies") for source, _ in wrong.volumes("a")])         # where it was
        self.assertNotIn("moovies", right)

    def test_folders_nothing_uses(self):
        file = to_yaml(HEAD + "#a = (@move)\n$in > #a\n")
        self.assertEqual(yaml.read(file).design.unattached_folders, ("/volume2/x/out",))
        text, _ = edited(file, "$x_out = $x(out)\n", "$x_new = $x(new)\n")
        self.assertEqual(yaml.read(text).design.unattached_folders, ("/volume2/x/new",))
        self.assertNotIn("x-hopper-yard", edited(file, "$x_out = $x(out)\n", "")[0])

    def test_another_name_another_default_and_another_env_file(self):
        file = to_yaml(HEAD.replace("$root = /volume2/x", "<X> = /volume2/x\n$root = <X>") + "#a = (@move)\n$in > #a > $out\n")
        self.assertIn("name: t\n", edited(file, "stack s", "stack t")[0])
        self.assertEqual(edited(file, "<X> = /volume2/x", "<X> = /volume3/x")[0], file.replace("/volume2/x", "/volume3/x"))
        self.assertEqual(ComposeFile(edited(file, "stack.env", "other.env")[0]).env_files("a"), ["other.env"])


class JsonTests(unittest.TestCase):
    """A .json has values where the file has variables."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        (self.folder / "stack.env").write_text("PROCESSORS=http://p\nPOSTPROCESSORS=http://q\nINBOX=/volume2/inbox\nPUID=1026\nAPPRISE_URLS=hush\n")

    def write(self, text: str, name: str, onto: str) -> tuple[str, list[Mistake]]:
        return formats.write(formats.read(text, name, self.folder), formats.COMPOSE, onto)

    def json(self, file: str) -> dict:
        return json.loads(formats.write(formats.read(file, "x.yaml", self.folder), formats.JSON)[0])

    def test_with_nothing_changed_every_file_is_as_it_was(self):
        tried = 0
        for path in stack_files():
            text = path.read_text()
            if formats.read(text, "x.yaml", self.folder).stack.missing() or any(m.level == "error" for m in yaml.read(text).said):
                continue
            with self.subTest(path.name):
                self.assertEqual(self.write(json.dumps(self.json(text)), "x.json", text)[0], text)
                tried += 1
        self.assertGreater(tried, 12)

    def test_a_share_that_only_the_env_file_knows(self):
        """${INBOX}/.work and /volume2/inbox/.work are one folder."""
        file = to_yaml("stack s\n<INBOX>\n$r = <INBOX>\n$in = $r(in)\n$out = $r(out)\n#a = (@move)\n$in > #a > $out\n") \
            .replace("      HOPPER_PROCESS", "      HOPPER_WORKSPACE: ${INBOX:?}/.hopper/a\n      HOPPER_PROCESS")
        self.assertEqual(self.write(json.dumps(self.json(file)), "x.json", file)[0], file)

    def test_one_value_changed_is_one_value(self):
        file = stack_text("hop/tv.yaml")
        content = self.json(file)
        content["hoppers"][0]["preprocess"]["max_files"] = 7
        text, said = self.write(json.dumps(content), "x.json", file)
        self.assertEqual(changed_lines(file, text), ([], ["      HOPPER_MAX_FILES: '7'"]))
        self.assertNotIn("hush", text + str(said))


class StackTests(unittest.TestCase):
    def test_a_stack_says_all_of_it(self):
        """So what it leaves out goes: there's nothing it has no words for but its container's."""
        file = "name: s\n" + one("HOPPER_WORKSPACE: .work").replace("    environment:\n", "    mem_limit: 1g\n    environment:\n")
        stack = json.loads(formats.write(formats.read(file), formats.STACK)[0])
        del stack["hoppers"][0]["workspace"], stack["hoppers"][0]["docker"]
        text, said = formats.write(formats.read(json.dumps(stack), "x.stack"), formats.COMPOSE, file)
        self.assertEqual((text, said), ("name: s\n" + ONE.replace("    environment:\n", "    mem_limit: 1g\n    environment:\n"), []))


class ByHandTests(unittest.TestCase):
    def test_the_check_for_real_stacks_finds_only_the_ones_without_a_name(self):
        sys.path.insert(0, str(TESTS / "by_hand"))
        import stacks
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(stacks.main([str(STACKS)]), 1)
        found = out.getvalue().splitlines()
        self.assertEqual({line.strip() for line in found if line.startswith("    ")}, {"a .stack can't say it: the stack has no name (compose's top-level name:)"})
        self.assertRegex(found[-1], r"^\d+ stacks, 4 with something wrong$")


if __name__ == "__main__":
    unittest.main()
