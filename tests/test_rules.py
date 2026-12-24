"""rules: what a stack's hoppers must keep to, to work together, asked of its graph."""
import unittest

import helpers
from hop.rules import check
from hopper.spec.design import Design

assert helpers.STACKS.is_dir()          # importing it puts hop and hopper on the path

BOX = "/volume2/movies/.hopperstack/test"


def item(name, input=None, output=None, unprocessed=None, *rules, **more):
    said = {"name": name, "input": input, "output": output, "unprocessed": unprocessed, **more}
    if rules:
        said["process"] = {"kind": "standard", "name": "move", "arguments": list(rules)}
    return {key: value for key, value in said.items() if value is not None}


def said(*items, values=None, **more):
    """Every message, with its level in front unless it's a problem."""
    return [problem.message if problem.level == "problem" else f"{problem.level}: {problem.message}"
            for problem in check(Design("test", items, **more), values or {})]


class FolderTests(unittest.TestCase):
    def test_nothing_to_say(self):
        self.assertEqual(said(item("sort", "/volume2/movies/in", BOX, None, "*.mkv", "films/{name}", "tv/{name}"), item("films", f"{BOX}/films", "sorted"),
                              item("tv", f"{BOX}/tv", "sorted", "/volume2/movies/odd"), item("odd", "/volume2/movies/odd", "/volume2/movies/x")), [])

    def test_a_hopper_with_no_input(self):
        self.assertEqual(said(item("a", output="/v/out")), ["a has no input folder: connect it, or give it one"])

    def test_an_input_that_isn_t_a_whole_path_once_it_s_filled_in(self):
        self.assertEqual(said(item("a", "${IN}/x"), variables={"IN": "books"}), ["a's input must be an absolute path, not books/x"])

    def test_two_hoppers_on_one_folder(self):
        self.assertEqual(said(item("a", "${M}/in", "/v/a"), item("b", "/v/in", "/v/b"), variables={"M": "/v"}),
                         ["a and b all watch /v/in: only one hopper may watch a folder (a splitter can fan it out)"])

    def test_a_watched_folder_inside_another(self):
        self.assertEqual(said(item("a", "/v/in", "/v/a"), item("b", "/v/in/x/deeper", "/v/b")),
                         ["b watches /v/in/x/deeper, inside a's input: a would take its files first"])

    def test_a_circle(self):
        self.assertEqual(said(item("a", "/v/x", "/v/y"), item("b", "/v/y", "/v/x")), ["files go round in a circle: a → b → a"])

    def test_a_pipe_nothing_fills(self):
        self.assertEqual(said(item("films", f"{BOX}/films", "/volume2/movies/sorted")),
                         [f"films watches {BOX}/films, which nothing fills any more: connect it to the hopper that should feed it"])
        self.assertIn(", or give sort a move rule into films",
                      said(item("sort", "/volume2/movies/in", BOX, None, "*", "tv/{name}"), item("films", f"{BOX}/films"), item("tv", f"{BOX}/tv"))[0])


class HiddenFolderTests(unittest.TestCase):
    """.hopperstack/<stack> is for this stack's pipes, .hopper for workspaces."""

    def test_another_stack_s_pipes(self):
        self.assertEqual(said(item("a", "/volume2/movies/in", "/volume2/movies/.hopperstack/other/b")),
                         ["/volume2/movies/.hopperstack/other/b is in the chain folders of stack other, not test: a pipeline stays inside one stack"])

    def test_every_stack_s_pipes(self):
        self.assertEqual(said(item("a", "/v/in", "/v/.hopperstack")), ["/v/.hopperstack holds the chain folders of every stack: a pipeline stays inside one stack"])

    def test_a_folder_among_the_workspaces(self):
        self.assertEqual(said(item("a", "/v/.hopper/inbox", "/v/sorted", "/v/odd")),
                         ["/v/.hopper/inbox is inside .hopper, where hoppers keep their workspaces: use a folder of its own"])

    def test_what_isn_t_a_pipe_among_the_pipes(self):
        found = said(item("a", "/volume2/movies/in", f"{BOX}/b"), item("b", f"{BOX}/b", "/volume2/movies/out", f"{BOX}/left", workspace=f"{BOX}/.hopper/b"))
        self.assertEqual(found, [f"b sets files aside inside .hopperstack ({BOX}/left), which holds only the folders between hoppers",
                                 f"b keeps its workspace inside .hopperstack ({BOX}/.hopper/b), which holds only the folders between hoppers"])

    def test_a_pipe_has_its_watcher_s_name(self):
        for folder, why in ((f"{BOX}/c", "the folder that feeds a hopper called c"), (f"{BOX}/b/x", "only a part of the folder that feeds it"),
                            (BOX, "which holds every folder between the stack's hoppers")):
            self.assertEqual(said(item("a", "/volume2/movies/in", folder, None, "*", "x/{name}") if folder == BOX else item("a", "/volume2/movies/in", folder),
                                  item("b", folder, "/volume2/movies/out"))[0], f"b watches {folder}, {why}: connect a to b again")


class SplitterTests(unittest.TestCase):
    def split(self, *rules, **more):
        return said(item("sort", "/volume2/movies/in", BOX, None, *rules, **more), item("films", f"{BOX}/films", "/volume2/movies/x"))

    def test_a_rule_that_s_not_filled_in(self):
        self.assertEqual(self.split("", "films/{name}"), ["sort's rule into films/{name} has no globs yet, so it moves nothing: type them in its form"])

    def test_files_nobody_takes(self):
        self.assertEqual(self.split("*.mkv", "films/{name}", "*.mp3", "music/{name}"),
                         ["sort moves *.mp3 to music/{name}, outside its branches (films), where no hopper takes them"])
        self.assertEqual(self.split("*.mkv", "films/{name}", "films{choose:2}/{name}")[-2:],
                         ["sort's films{choose:2} chooses films0, which no hopper takes from (films): add one, or choose from fewer",
                          "sort's films{choose:2} chooses films1, which no hopper takes from (films): add one, or choose from fewer"])

    def test_a_folder_of_its_own_with_nobody_s_input_in_it(self):
        """It's no splitter because somebody watches a folder in its output: only when a rule fills it."""
        self.assertEqual(said(item("a", "/v/in", "/v/out", "/v/odd", "*.pdf", "pdf/{name}"), item("b", "/v/out/other", "/v/x")), [])
        self.assertEqual(said(item("a", "/v/in", "/v/out", "/v/odd", "*.pdf", "pdf/{name}", "* ", "other/{name}"), item("b", "/v/out/other", "/v/x")),
                         ["a moves *.pdf to pdf/{name}, outside its branches (other), where no hopper takes them"])

    def test_no_rules_at_all(self):
        self.assertIn("sort moves every file into test as it arrived, outside its branches, where no hopper takes it: give it a rule into each branch", self.split())

    def test_a_processor_that_decides_itself(self):
        self.assertEqual(self.split(process={"kind": "git", "location": "https://g/hopper-filebot.git@v1"}),
                         ["sort runs filebot, which decides itself where files go, and its output holds every folder between the stack's hoppers: "
                          "give it a folder of its own"])


class ShareTests(unittest.TestCase):
    """A pipeline in one share is fine. One that isn't changes share inside a hopper, and there it's that
    hopper's staging that says whether somebody knows: reflink no, reflink-or-copy perhaps, copy yes."""
    ACROSS = {"output": "/volume2/movies/new", "unprocessed": "/volume2/movies/odd", "workspace": "/volume2/movies/.hopper/take"}

    def across(self, staging=None, **more):
        take = item("take", "/volume2/downloads/films", **{**self.ACROSS, **more}, preprocess={"staging": staging} if staging else None)
        return said(take, item("name", "/volume2/movies/new", "/volume2/movies/sorted"))

    def test_by_the_staging(self):
        where = "take gets its files from the share /volume2/downloads and puts them in /volume2/movies"
        self.assertEqual(self.across("reflink"), [f"{where}, and its staging is reflink, which can't go from one share to another: "
                                                  "make it reflink-or-copy, or copy"])
        self.assertEqual(self.across(), [f"warning: {where}: each may be copied in full, as a reflink can't go from one share to another "
                                         "(staging copy says you know)"])
        self.assertEqual(self.across("reflink-or-copy"), self.across())
        self.assertEqual(self.across("copy"), [])

    def test_what_it_renames_between_is_in_one_share(self):
        """Whatever the staging: hopper doesn't start when it isn't."""
        why = "files are renamed from its workspace into its output or its unprocessed folder, so the three have to be in one share"
        self.assertEqual(self.across("copy", workspace=None, unprocessed=None),
                         [f"take's output is in the share /volume2/movies, and its workspace and unprocessed folder in /volume2/downloads: {why}"])
        self.assertEqual(self.across("copy", unprocessed="/volume2/junk/x"),
                         [f"take's output is in the share /volume2/movies, and its unprocessed folder in /volume2/junk: {why}"])

    def test_two_folders_of_one_share_are_in_one_share(self):
        self.assertEqual(said(item("a", "${IN}/x", "${OUT}/y"), variables={"IN": "/volume2/books/in", "OUT": "/volume2/books/out"}), [])
        self.assertEqual(said(item("a", "/srv/one/x", "/srv/two/y")), [])

    def test_the_env_file_can_put_them_apart(self):
        apart = item("a", "${IN}/x", "${OUT}/y", "${OUT}/odd", workspace="${OUT}/.hopper/a", preprocess={"staging": "${HOW}"})
        variables = {"IN": "/volume2/a", "OUT": "/volume2/a", "HOW": "reflink"}
        self.assertEqual(said(apart, variables=variables), [])
        self.assertIn("its staging is reflink", said(apart, variables=variables, values={"OUT": "/volume2/b"})[0])

    def test_a_folder_that_can_t_be_told_is_nothing_to_complain_of(self):
        self.assertEqual(said(item("a", "${IN}/x", "/volume2/books/y"), variables={"IN": None}), [])


if __name__ == "__main__":
    unittest.main()
