"""blueprint: hopper's rules, as copied into hopper-yard."""
import unittest

from helpers import stack_files
from hopper_yard import blueprint
from hopper_yard.blueprint import INPUT, NAME, OUTPUT, POSTPROCESS, PROCESS, UNPROCESSED, WORKSPACE
from hopper_yard.translate import read_stack


class FillInDefaultsTests(unittest.TestCase):
    """The one function that knows hopper's defaults."""

    def test_unset_folders_get_hoppers_defaults_beside_the_input(self):
        uses = blueprint.fill_in_defaults({NAME: "movies", INPUT: "/volume2/movies/_download"})
        self.assertEqual(uses[OUTPUT], "/volume2/movies/processed")
        self.assertEqual(uses[UNPROCESSED], "/volume2/movies/_unprocessed")
        self.assertEqual(uses[WORKSPACE], "/volume2/movies/.hopper/movies")
        self.assertEqual(uses[PROCESS], ".")

    def test_a_relative_folder_sits_beside_the_input(self):
        uses = blueprint.fill_in_defaults({INPUT: "/volume2/movies/_download", OUTPUT: "sorted",
                                           UNPROCESSED: ".hopperyard/s/pass/x"})
        self.assertEqual(uses[OUTPUT], "/volume2/movies/sorted")
        self.assertEqual(uses[UNPROCESSED], "/volume2/movies/.hopperyard/s/pass/x")

    def test_an_absolute_folder_or_a_variable_is_kept(self):
        uses = blueprint.fill_in_defaults({INPUT: "${MOVIES}/_download", OUTPUT: "/volume2/tv/sorted",
                                           UNPROCESSED: "${MOVIES}/_unsorted"})
        self.assertEqual(uses[OUTPUT], "/volume2/tv/sorted")
        self.assertEqual(uses[UNPROCESSED], "${MOVIES}/_unsorted")
        self.assertEqual(uses[WORKSPACE], "${MOVIES}/.hopper")      # no name: hopper refuses it anyway

    def test_blank_is_unset(self):
        uses = blueprint.fill_in_defaults({INPUT: "/v/in", OUTPUT: "  ", UNPROCESSED: None})
        self.assertEqual(uses[OUTPUT], "/v/processed")
        self.assertEqual(uses[UNPROCESSED], "/v/_unprocessed")

    def test_without_an_input_folders_stay_as_written(self):
        uses = blueprint.fill_in_defaults({OUTPUT: "sorted"})
        self.assertEqual(uses[OUTPUT], "sorted")

    def test_every_test_hopper_ends_up_with_absolute_folders(self):
        for file in stack_files():
            for hopper in read_stack(file.read_text()).hoppers:
                uses = blueprint.fill_in_defaults(hopper.settings())
                for setting in (INPUT, OUTPUT, UNPROCESSED, WORKSPACE):
                    with self.subTest(file=file.name, hopper=hopper.name, setting=setting):
                        self.assertTrue(blueprint.is_absolute(uses[setting]), uses[setting])


class SplittingTests(unittest.TestCase):

    def test_steps_are_shell_command_lines(self):
        self.assertEqual(blueprint.split_steps('cleanup "*.nfo" "*.txt"; notify problems'),
                         [["cleanup", "*.nfo", "*.txt"], ["notify", "problems"]])

    def test_new_lines_separate_steps_and_a_trailing_semicolon_is_nothing(self):
        self.assertEqual(blueprint.split_steps("cleanup\ncalibre-add\nnotify\n"),
                         [["cleanup"], ["calibre-add"], ["notify"]])
        self.assertEqual(blueprint.split_steps("cleanup; calibre-add; gotify;"),   # >- folded, as on the NAS
                         [["cleanup"], ["calibre-add"], ["gotify"]])

    def test_process_is_one_command_and_new_lines_are_spaces(self):
        self.assertEqual(blueprint.split_process('. TheMovieDB "{ny} {vf}"\n-non-strict'),
                         [".", "TheMovieDB", "{ny} {vf}", "-non-strict"])

    def test_process_that_hopper_couldnt_read(self):
        with self.assertRaises(ValueError):
            blueprint.split_process("move; copy")
        with self.assertRaises(ValueError):
            blueprint.split_process('move "unclosed')


class SameMeaningTests(unittest.TestCase):

    def test_process_compares_words_not_quoting(self):
        self.assertTrue(blueprint.same_meaning(PROCESS, '. TheMovieDB "{ny} {vf}"', ". TheMovieDB '{ny} {vf}'"))
        self.assertFalse(blueprint.same_meaning(PROCESS, ". a b", ". a 'b c'"))

    def test_postprocess_compares_steps(self):
        self.assertTrue(blueprint.same_meaning(POSTPROCESS, "cleanup; notify", "cleanup\nnotify\n"))
        self.assertFalse(blueprint.same_meaning(POSTPROCESS, "notify jellyfin", "notify; jellyfin"))

    def test_folders_must_match_exactly_and_blank_is_unset(self):
        self.assertFalse(blueprint.same_meaning(OUTPUT, "sorted", "/volume2/movies/sorted"))
        self.assertTrue(blueprint.same_meaning(OUTPUT, None, "  "))
        self.assertFalse(blueprint.same_meaning(OUTPUT, None, "sorted"))

    def test_a_value_hopper_cant_read_is_only_the_same_as_itself(self):
        self.assertTrue(blueprint.same_meaning(PROCESS, 'move "x', 'move "x'))
        self.assertFalse(blueprint.same_meaning(PROCESS, 'move "x', "move 'x"))


class WordsAndNamesTests(unittest.TestCase):

    def test_module_kinds(self):
        for word in (".", "process", "process.py"):
            self.assertEqual(blueprint.module_kind(word), "yours")
        for word in ("move", "mv", "copy", "cp", "rename", "none"):
            self.assertEqual(blueprint.module_kind(word), "built-in")
        self.assertEqual(blueprint.module_kind("filebot"), "unknown")

    def test_names(self):
        self.assertIsNone(blueprint.name_problem("movies-2"))
        for bad in (None, "", "Movies", "_pass", "-x", "a" * 33, "job", "dry", "movies-dry"):
            self.assertIsNotNone(blueprint.name_problem(bad), bad)


if __name__ == "__main__":
    unittest.main()
