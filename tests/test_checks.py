"""checks: the rules a stack's hoppers must keep to work together."""
import unittest

from helpers import stack_text
from hopper_yard import checks
from hopper_yard.model import Hopper, Mount, Stack
from hopper_yard.translate import read_stack


def hopper(name, input, output=None, unprocessed=None, shares=("/volume2/movies",)):
    """A hopper mounting the given shares, made in code."""
    return Hopper(name=name, input=input, output=output, unprocessed=unprocessed, service=name,
                  mounts=[Mount(share, share) for share in shares])


def messages(*hoppers, name="test"):
    return [problem.message for problem in checks.check_stack(Stack(name=name, hoppers=list(hoppers)))]


class GoodStacksTests(unittest.TestCase):

    def test_the_good_stacks_have_no_problems(self):
        for name in ("nas/media.yaml", "hopper/compose.yaml", "made/chain.yaml", "made/fanout.yaml",
                     "made/fanin.yaml", "made/awkward.yaml"):
            with self.subTest(stack=name):
                self.assertEqual(checks.check_stack(read_stack(stack_text(name))), [])

    def test_a_single_nas_file_only_lacks_a_name(self):
        problems = checks.check_stack(read_stack(stack_text("nas/movies.yaml")))
        self.assertEqual([p.message for p in problems], ["the stack has no name (compose's top-level name:)"])


class FolderRuleTests(unittest.TestCase):

    def test_a_broken_pipe(self):
        problems = checks.check_stack(read_stack(stack_text("made/broken.yaml")))
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing fills", problems[0].message)
        self.assertEqual((problems[0].hoppers, problems[0].folder),
                         (["movies"], "/volume2/movies/.hopperstack/broken/movies"))

    def test_two_hoppers_on_one_folder(self):
        found = messages(hopper("a", "/volume2/movies/_download", "sorted"),
                         hopper("b", "/volume2/movies/_download", "other"))
        self.assertEqual(len(found), 1)
        self.assertIn("a and b all watch /volume2/movies/_download", found[0])

    def test_a_watched_folder_inside_another(self):
        found = messages(hopper("a", "/volume2/movies/in", "/volume2/movies/out"),
                         hopper("b", "/volume2/movies/in/deeper", "/volume2/movies/out2"))
        self.assertEqual(len(found), 1)
        self.assertIn("b watches /volume2/movies/in/deeper, inside a's input", found[0])

    def test_a_circle(self):
        found = messages(hopper("a", "/volume2/movies/x", "/volume2/movies/y"),
                         hopper("b", "/volume2/movies/y", "/volume2/movies/x"))
        self.assertEqual(found, ["files go round in a circle: a → b → a"])

    def test_a_hopper_feeding_itself(self):
        found = messages(hopper("a", "/volume2/movies/x", "/volume2/movies/x"))
        self.assertEqual(found, ["files go round in a circle: a → a"])

    def test_folders_in_two_shares(self):
        found = messages(hopper("a", "/volume2/movies/in", "/volume2/tv/sorted",
                                shares=("/volume2/movies", "/volume2/tv")))
        self.assertEqual(len(found), 1)
        self.assertIn("a's folders span shares (movies, tv)", found[0])

    def test_a_folder_outside_the_mounted_shares(self):
        found = messages(hopper("a", "/volume2/movies/in", "/volume2/tv/sorted"))
        self.assertEqual(found, ["a's folder /volume2/tv/sorted is in no share it mounts"])

    def test_no_share_mounted(self):
        self.assertEqual(messages(hopper("a", "/volume2/movies/in", shares=())), ["a mounts no share"])

    def test_a_share_mounted_under_another_name_is_said_so_before_deploying(self):
        one = hopper("a", "/movies/in", shares=())
        one.mounts = [Mount("/volume2/movies", "/movies"), Mount("/volume1/docker/hopper/x/a/data", "/data")]
        self.assertEqual(messages(one), ["a mounts /volume2/movies at /movies: mount each share at its own "
                                         "path (/volume2/movies:/volume2/movies) and use that path in its settings"])

    def test_a_share_written_with_a_trailing_slash_is_its_own_path(self):
        one = hopper("a", "/volume2/movies/in", shares=())
        one.mounts = [Mount("/volume2/movies/", "/volume2/movies/")]
        self.assertEqual(messages(one), [])


class NamespaceTests(unittest.TestCase):
    """.hopperstack/<stack> holds only this stack's chain folders; .hopper only workspaces."""

    def test_a_chain_folder_of_another_stack(self):
        found = messages(hopper("a", "/volume2/movies/_download", "/volume2/movies/.hopperstack/other/b"),
                         name="mine")
        self.assertEqual(len(found), 1)
        self.assertIn("is in the chain folders of stack other, not mine", found[0])

    def test_a_folder_inside_hoppers_own_dot_hopper(self):
        found = messages(hopper("a", "/volume2/movies/.hopper/inbox", "/volume2/movies/sorted",
                                unprocessed="/volume2/movies/_unsorted"))
        self.assertEqual(found, ["/volume2/movies/.hopper/inbox is inside .hopper, where hoppers keep "
                                 "their workspaces: use a folder of its own"])

    def test_set_aside_or_workspace_inside_the_yard(self):
        chained = hopper("b", "/volume2/movies/.hopperstack/test/b", "/volume2/movies/sorted")
        found = messages(hopper("a", "/volume2/movies/_download", "/volume2/movies/.hopperstack/test/b"),
                         chained)
        self.assertEqual(found, [])                 # hopper's own defaults are beside .hopperstack
        chained.unprocessed = "/volume2/movies/.hopperstack/test/left"
        chained.workspace = "/volume2/movies/.hopperstack/test/.hopper/b"
        found = messages(hopper("a", "/volume2/movies/_download", "/volume2/movies/.hopperstack/test/b"), chained)
        self.assertEqual(len(found), 2)
        self.assertIn("b sets files aside inside .hopperstack (/volume2/movies/.hopperstack/test/left)", found[0])
        self.assertIn("b keeps its workspace inside .hopperstack", found[1])

    def test_a_hopper_watches_the_folder_that_has_its_name(self):
        """That's how everything knows whose it is: hop's lines, the board's labels."""
        found = messages(hopper("a", "/volume2/movies/_download", "/volume2/movies/.hopperstack/test/c"),
                         hopper("b", "/volume2/movies/.hopperstack/test/c", "/volume2/movies/sorted"))
        self.assertEqual(found, ["b watches /volume2/movies/.hopperstack/test/c, the folder that feeds a hopper "
                                 "called c: connect a to b again"])


class NameAndInputTests(unittest.TestCase):

    def test_names(self):
        found = messages(hopper("Bad", "/volume2/movies/a"), hopper("ok", "/volume2/movies/b"),
                         hopper("ok", "/volume2/movies/c"), name="Bad Name")
        self.assertEqual(len(found), 3)
        self.assertIn("the stack's name 'Bad Name'", found[0])
        self.assertIn("service Bad: 'Bad' must be lower-case", found[1])
        self.assertEqual(found[2], "two hoppers are called ok")

    def test_a_service_with_a_blank_name(self):
        text = "name: x\nservices:\n  odd:\n    environment:\n      HOPPER_NAME: ''\n      HOPPER_INPUT: /v/in\n"
        stack = read_stack(text)
        self.assertEqual(stack.hoppers[0].label, "(odd)")
        found = [problem.message for problem in checks.check_stack(stack)]
        self.assertIn("service odd: a hopper's name is required", found)

    def test_inputs(self):
        found = messages(hopper("a", None), hopper("b", "relative/in"))
        self.assertEqual(found[0], "a has no input folder: connect it, or give it one")
        self.assertEqual(found[1], "b's input must be an absolute path, not relative/in")


if __name__ == "__main__":
    unittest.main()
