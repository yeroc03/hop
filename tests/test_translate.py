"""translate: compose file -> Stack -> compose file.

The round trip is the translator's main promise: a stack read and written
back unchanged is byte for byte the same file, and one changed setting is one
changed value in it. Every test stack is used.
"""
import shlex
import unittest

from helpers import STACKS, changed_lines, compose_problem, indent, stack_files, stack_text
from hopper_yard import blueprint
from hopper_yard.translate import read_stack, write_stack

# A new value for each setting, and the Hopper attribute that holds it.
NEW_VALUES = {
    blueprint.INPUT: ("input", "/volume9/changed/_in"),
    blueprint.OUTPUT: ("output", "/volume9/changed/out"),
    blueprint.UNPROCESSED: ("unprocessed", "/volume9/changed/aside"),
    blueprint.WORKSPACE: ("workspace", "/volume9/.hopper/changed"),
    blueprint.PROCESS: ("process", "copy *.changed"),
    blueprint.PROCESS_REPO: ("process_repo", "http://gitea.home.lan/hopper/changed.git@v9"),
    blueprint.POSTPROCESS: ("postprocess", "notify changed"),
}


def settings_of(stack):
    return [(hopper.service, hopper.settings()) for hopper in stack.hoppers]


class RoundTripTests(unittest.TestCase):

    def test_every_stack_comes_back_byte_for_byte(self):
        for file in stack_files():
            with self.subTest(file=str(file.relative_to(STACKS))):
                text = file.read_text()
                self.assertEqual(write_stack(read_stack(text)), text)

    def test_every_test_stack_is_real_compose(self):
        for file in stack_files():
            with self.subTest(file=str(file.relative_to(STACKS))):
                self.assertIsNone(compose_problem(file.read_text(), file.parent))


class OneChangeTests(unittest.TestCase):
    """One changed setting changes that value and nothing else, in every stack."""

    def test_one_setting_is_one_value(self):
        for file in stack_files():
            text = file.read_text()
            for index, hopper in enumerate(read_stack(text).hoppers):
                for setting, (attribute, value) in NEW_VALUES.items():
                    with self.subTest(file=str(file.relative_to(STACKS)), hopper=hopper.name,
                                      setting=setting):
                        stack = read_stack(text)
                        setattr(stack.hoppers[index], attribute, value)
                        after = write_stack(stack)

                        removed, added = changed_lines(text, after)
                        self.assertEqual(len(added), 1)
                        self.assertIn(setting, added[0])
                        if removed:                     # nothing taken out: it was inherited, or new
                            self.assertIn(setting, removed[0])
                            for line in removed[1:]:    # the rest of a block's lines
                                self.assertGreater(indent(line), indent(removed[0]))

                        expected = read_stack(text)
                        setattr(expected.hoppers[index], attribute, value)
                        self.assertEqual(settings_of(read_stack(after)), settings_of(expected))

    def test_the_same_meaning_in_other_words_changes_nothing(self):
        for file in stack_files():
            text = file.read_text()
            stack = read_stack(text)
            for hopper in stack.hoppers:
                if hopper.process:
                    hopper.process = shlex.join(blueprint.split_process(hopper.process))
                if hopper.postprocess:
                    hopper.postprocess = "\n".join(shlex.join(step) for step in hopper.steps)
            with self.subTest(file=str(file.relative_to(STACKS))):
                self.assertEqual(write_stack(stack), text)

    def test_unsetting_a_setting_takes_its_line_out(self):
        text = stack_text("nas/media.yaml")
        stack = read_stack(text)
        stack.hopper("books").unprocessed = None
        self.assertEqual(changed_lines(text, write_stack(stack)),
                         (["      HOPPER_UNPROCESSED: _unsorted"], []))

    def test_a_block_setting_changed_keeps_the_rest(self):
        text = stack_text("nas/media.yaml")
        stack = read_stack(text)
        stack.hopper("movies").postprocess = "cleanup; notify; jellyfin"
        removed, added = changed_lines(text, write_stack(stack))
        self.assertEqual(added, ["      HOPPER_POSTPROCESS: cleanup; notify; jellyfin"])
        self.assertEqual(removed, ["      HOPPER_POSTPROCESS: >-", "        cleanup;",
                                   "        gotify;", "        jellyfin"])


class StackLevelTests(unittest.TestCase):

    def test_naming_a_stack_adds_one_line_at_the_top(self):
        text = stack_text("nas/books.yaml")
        stack = read_stack(text)
        stack.name = "media"
        self.assertEqual(write_stack(stack), "name: media\n" + text)

    def test_removing_a_hopper_removes_only_its_service(self):
        text = stack_text("nas/media.yaml")
        stack = read_stack(text)
        stack.hoppers.remove(stack.hopper("music"))
        removed, added = changed_lines(text, write_stack(stack))
        self.assertEqual(added, [])
        self.assertEqual(removed[0], "  music:")
        self.assertTrue(all("tv" not in line and "web" not in line for line in removed))
        self.assertEqual([h.name for h in read_stack(write_stack(stack)).hoppers],
                         ["books", "movies", "tv"])


class ReadingTests(unittest.TestCase):

    def test_what_is_a_hopper_a_web_ui_or_something_else(self):
        stack = read_stack(stack_text("hopper/compose.yaml"))
        self.assertEqual([h.name for h in stack.hoppers], ["movies", "tv", "music", "books"])
        self.assertEqual(stack.web_ui, "ui")
        self.assertEqual(stack.other_services, ["hopper-image", "hopper-web-image"])
        awkward = read_stack(stack_text("made/awkward.yaml"))
        self.assertEqual(awkward.other_services, ["orphan"])

    def test_the_nas_stack(self):
        stack = read_stack(stack_text("nas/media.yaml"), "media.yaml")
        self.assertEqual((stack.name, stack.file, stack.web_ui), ("media", "media.yaml", "web-ui"))
        movies = stack.hopper("movies")
        self.assertEqual(movies.service, "movies")
        self.assertEqual(movies.process,
                         '. TheMovieDB "{ny} {vf}" --file-filter "f.video && minutes >= 3" -non-strict')
        self.assertEqual(movies.arguments, ["TheMovieDB", "{ny} {vf}", "--file-filter",
                                            "f.video && minutes >= 3", "-non-strict"])
        self.assertEqual(movies.steps, [["cleanup"], ["gotify"], ["jellyfin"]])
        self.assertEqual(movies.module, "http://gitea.home.lan/hopper/filebot.git (unpinned)")


if __name__ == "__main__":
    unittest.main()
