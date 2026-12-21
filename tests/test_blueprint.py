"""blueprint: hopper's rules, as hopper-yard needs them (around hopper's contract)."""
import unittest

from helpers import stack_files
from hopper_yard import blueprint
from hopper.spec.contract import ContractError
from hopper_yard.blueprint import INPUT, NAME, OUTPUT, POSTPROCESS, PROCESS, UNPROCESSED, WORKSPACE
from hopper_yard.translate import read_stack


class FillInDefaultsTests(unittest.TestCase):
    """The one function that knows hopper's defaults."""

    def test_unset_folders_get_hoppers_defaults_beside_the_input(self):
        uses = blueprint.fill_in_defaults({NAME: "movies", INPUT: "/volume2/movies/_download"})
        self.assertEqual(uses[OUTPUT], "/volume2/movies/processed")
        self.assertEqual(uses[UNPROCESSED], "/volume2/movies/_unprocessed")
        self.assertEqual(uses[WORKSPACE], "/volume2/movies/.hopper/movies")
        self.assertEqual(uses[PROCESS], "move")                   # every file, as it arrived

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

    def test_the_settings_are_read_as_hopper_reads_them(self):
        steps = blueprint.read_postprocess('cleanup "*.nfo" "*.txt"; notify problems')
        self.assertEqual([step.words for step in steps], [["cleanup", "*.nfo", "*.txt"], ["notify", "problems"]])
        folded = blueprint.read_postprocess("cleanup; https://g/hopper-postprocessor/calibre-add.git; notify;")
        self.assertEqual([step.name for step in folded], ["cleanup", "calibre-add", "notify"])
        self.assertEqual(blueprint.read_postprocess(None), ())
        command = blueprint.read_process('https://g/hopper-processor/filebot.git@v1 TheMovieDB "{ny} {vf}"\n-non-strict')
        self.assertEqual((command.name, command.arguments), ("filebot", ("TheMovieDB", "{ny} {vf}", "-non-strict")))
        for unreadable in ("move; copy", 'move "unclosed', ". TheMovieDB"):
            with self.subTest(unreadable), self.assertRaises(ContractError):
                blueprint.read_process(unreadable)


class SameMeaningTests(unittest.TestCase):

    def test_process_compares_words_not_quoting(self):
        self.assertTrue(blueprint.same_meaning(PROCESS, '/x/filebot TheMovieDB "{ny} {vf}"',
                                               "/x/filebot TheMovieDB '{ny} {vf}'"))
        self.assertFalse(blueprint.same_meaning(PROCESS, "/x/a a b", "/x/a a 'b c'"))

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

    def test_with_step(self):
        self.assertEqual(blueprint.with_step(None, "delete"), "delete")
        self.assertEqual(blueprint.with_step("none", "delete"), "delete")
        self.assertEqual(blueprint.with_step("notify", "delete"), "notify; delete")
        self.assertEqual(blueprint.with_step("cleanup *.nfo\nnotify", "delete"), "cleanup *.nfo;\nnotify;\ndelete")

    def test_names(self):
        self.assertIsNone(blueprint.name_problem("movies-2"))
        for bad in (None, "", "Movies", "_pass", "-x", "a" * 33, "job", "dry", "movies-dry"):
            self.assertIsNotNone(blueprint.name_problem(bad), bad)


if __name__ == "__main__":
    unittest.main()
