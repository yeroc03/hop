"""edits: the board's actions, from a new stack to fan-out and fan-in.

Each test checks the hoppers' settings an action leaves, that the stack then
has no problems (or the one expected), and, where it writes a file, that
compose accepts it.
"""
import unittest

from helpers import STACKS, changed_lines, compose_problem, stack_text
from hopper_yard import edits, templates
from hopper_yard.checks import check_stack
from hopper_yard.edits import EditError
from hopper_yard.translate import read_stack, write_stack

MOVIES = "/volume2/movies"
PASS = f"{MOVIES}/.hopperyard/films/pass"     # movies_stack is called films


def problems(stack):
    return [problem.message for problem in check_stack(stack)]


def movies_stack():
    """A new stack with two hoppers in the movies share: filter watching
    _download, and movies with no input yet."""
    stack = edits.new_stack("films", "films.yaml")
    edits.add_hopper(stack, "filter", MOVIES, input=f"{MOVIES}/_download", process="move *.mkv")
    edits.add_hopper(stack, "movies", MOVIES, output=f"{MOVIES}/sorted")
    return stack


class NewStackTests(unittest.TestCase):

    def test_a_new_stack_is_its_name_and_a_web_ui(self):
        stack = edits.new_stack("films", "films.yaml")
        self.assertEqual((stack.name, stack.file, stack.web_ui, stack.hoppers), ("films", "films.yaml", "web-ui", []))
        self.assertIsNone(compose_problem(write_stack(stack), STACKS / "nas"))
        self.assertIn('command: ["--root", "/volume1/docker/hopper/films"]', stack.source)

    def test_images_from_a_registry(self):
        # REGISTRY in hopper-yard's .env: new web UIs and hoppers are written with
        # the registry's full names, and still read back as a web UI and hoppers.
        for registry in ("gitea.home.lan/hopper", "gitea.home.lan/hopper/", "http://gitea.home.lan/hopper/"):
            setup = templates.with_registry(templates.DEFAULT_SETUP, registry)
            stack = edits.new_stack("films", "films.yaml", setup)
            edits.add_hopper(stack, "movies", MOVIES, input=f"{MOVIES}/_download", setup=setup)
            text = write_stack(stack, setup)
            self.assertIn("image: gitea.home.lan/hopper/hopper-web:latest\n", text)
            self.assertIn("image: gitea.home.lan/hopper/hopper:latest\n", text)
            again = read_stack(text, "films.yaml")
            self.assertEqual((again.web_ui, [h.name for h in again.hoppers]), ("web-ui", ["movies"]))
            self.assertIsNone(compose_problem(text, STACKS / "nas"))

    def test_no_registry_writes_the_images_built_here(self):
        self.assertIs(templates.with_registry(templates.DEFAULT_SETUP, " "), templates.DEFAULT_SETUP)
        self.assertIn("image: hopper-web:latest\n", write_stack(edits.new_stack("films", "films.yaml")))

    def test_a_stack_name_compose_refuses(self):
        with self.assertRaises(EditError):
            edits.new_stack("Films!", "films.yaml")

    def test_naming_an_unnamed_stack(self):
        stack = read_stack(stack_text("nas/books.yaml"))
        edits.name_stack(stack, "media")
        self.assertTrue(write_stack(stack).startswith("name: media\n"))

    def test_renaming_a_stack_with_hoppers_is_refused(self):
        with self.assertRaises(EditError):
            edits.name_stack(read_stack(stack_text("nas/media.yaml")), "films")


class AddHopperTests(unittest.TestCase):

    def test_a_new_hopper_is_written_like_the_others(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        edits.add_hopper(stack, "camera", MOVIES, input=f"{MOVIES}/_camera", output="sorted",
                         process='move "{date}/{name}"', postprocess="notify")
        text = write_stack(stack)
        self.assertIsNone(compose_problem(text, STACKS / "nas"))
        removed, added = changed_lines(stack_text("nas/media.yaml"), text)
        self.assertEqual(removed, [])
        self.assertEqual(added, [
            "  camera:",
            "    image: hopper:latest",
            "    container_name: hopper-media-camera",
            "    restart: unless-stopped",
            "    init: true",
            "    stop_grace_period: 30s",
            "    env_file:",
            "      stack.env",
            "    environment:",
            "      HOPPER_NAME: camera",
            "      HOPPER_INPUT: /volume2/movies/_camera",
            "      HOPPER_OUTPUT: sorted",
            "      HOPPER_PROCESS: 'move \"{date}/{name}\"'",     # yaml-edit's quoting
            "      HOPPER_POSTPROCESS: notify",
            "    volumes:",
            "      - /var/run/docker.sock:/var/run/docker.sock",
            "      - /volume1/docker/hopper/media/camera/data:/data",
            "      - /volume2/movies:/volume2/movies",
        ])
        camera = read_stack(text).hopper("camera")
        self.assertEqual((camera.input, camera.output, camera.process), (f"{MOVIES}/_camera", "sorted",
                                                                         'move "{date}/{name}"'))

    def test_what_add_hopper_refuses(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        for name, share, input in (("Bad", MOVIES, None), ("movies", MOVIES, None),
                                   ("web-ui", MOVIES, None), ("x", MOVIES, "/volume2/tv/_download")):
            with self.subTest(name=name, input=input), self.assertRaises(EditError):
                edits.add_hopper(stack, name, share, input=input)
        with self.assertRaises(EditError):              # an unnamed stack: no data folder for it
            edits.add_hopper(read_stack(stack_text("nas/books.yaml")), "x", "/volume2/books")

    def test_removing_a_hopper_leaves_a_broken_pipe(self):
        stack = read_stack(stack_text("made/chain.yaml"))
        edits.remove_hopper(stack, "encode")
        self.assertEqual(len(problems(stack)), 1)
        self.assertIn("movies watches /volume2/movies/.hopperyard/chain/pass/encode, which nothing fills", problems(stack)[0])


class ConnectTests(unittest.TestCase):

    def test_in_series(self):
        stack = movies_stack()
        edits.connect(stack, "filter", "movies")
        filter, movies = stack.hopper("filter"), stack.hopper("movies")
        self.assertEqual((filter.output, movies.input), (f"{PASS}/filter", f"{PASS}/filter"))
        self.assertEqual(movies.unprocessed, f"{MOVIES}/_unprocessed")    # outside .hopperyard
        self.assertEqual(movies.workspace, f"{MOVIES}/.hopper/movies")    # in hopper's own .hopper
        self.assertEqual(problems(stack), [])
        self.assertIsNone(compose_problem(write_stack(stack), STACKS / "nas"))

    def test_inserting_a_hopper_in_front_of_another(self):
        text = stack_text("nas/media.yaml")
        stack = read_stack(text)
        edits.add_hopper(stack, "filter", MOVIES, process="move *.mkv *.mp4")
        edits.insert_before(stack, "filter", "movies")
        filter, movies = stack.hopper("filter"), stack.hopper("movies")
        chain = f"{MOVIES}/.hopperyard/media/pass/filter"
        self.assertEqual((filter.input, filter.output), (f"{MOVIES}/_download", chain))
        self.assertEqual((movies.input, movies.unprocessed), (chain, f"{MOVIES}/_unsorted"))
        self.assertEqual(movies.workspace, f"{MOVIES}/.hopper/movies")
        self.assertEqual(filter.unprocessed, f"{MOVIES}/_unsorted")
        self.assertEqual(problems(stack), [])
        removed, added = changed_lines(text, write_stack(stack))
        self.assertEqual(removed, ["      HOPPER_INPUT: /volume2/movies/_download",
                                   "      HOPPER_UNPROCESSED: _unsorted",
                                   "      HOPPER_POSTPROCESS: >-",
                                   "        ${POSTPROCESSORS}/jellyfin.git"])
        self.assertIn("      HOPPER_INPUT: /volume2/movies/.hopperyard/media/pass/filter", added)
        self.assertIn("      HOPPER_WORKSPACE: /volume2/movies/.hopper/movies", added)
        # movies now takes from the yard: it deletes what it takes, its steps one a line
        self.assertEqual(movies.postprocess, "cleanup;\nnotify;\n${POSTPROCESSORS}/jellyfin.git;\ndelete")
        self.assertIn("      HOPPER_POSTPROCESS: |-", added)

    def test_fan_out(self):
        stack = movies_stack()
        edits.add_hopper(stack, "shorts", MOVIES, output=f"{MOVIES}/shorts")
        edits.connect(stack, "filter", "movies", branch="long")
        edits.connect(stack, "filter", "shorts", branch="short")
        self.assertEqual(stack.hopper("filter").output, f"{PASS}/filter")
        self.assertEqual(stack.hopper("movies").input, f"{PASS}/filter/long")
        self.assertEqual(stack.hopper("shorts").input, f"{PASS}/filter/short")
        self.assertTrue(stack.folders()[stack.hopper("filter").output_folder].fans_out)
        # filter's move *.mkv places files where they arrived, outside the branches
        self.assertEqual(problems(stack), [
            "filter moves *.mkv to where they arrived, outside its branches (long, short), "
            "where no hopper takes them",
            "filter has no move rule into its branch long, so nothing reaches it",
            "filter has no move rule into its branch short, so nothing reaches it"])
        edits.change_hopper(stack, "filter", {"process": "move *.mkv long/{name} *.mp4 short/{name}"})
        self.assertEqual(problems(stack), [])

    def test_fan_out_by_choose(self):
        # move's {choose:N} spreads releases over N branches: enc{choose:3} is enc0, enc1, enc2
        stack = movies_stack()
        edits.remove_hopper(stack, "movies")
        for n in range(3):
            edits.add_hopper(stack, f"enc{n}", MOVIES, output=f"{MOVIES}/encoded")
            edits.connect(stack, "filter", f"enc{n}", branch=f"enc{n}")
        edits.change_hopper(stack, "filter", {"process": "move *.mkv enc{choose:3}/{parent}/{name}"})
        self.assertEqual(problems(stack), [])
        edits.change_hopper(stack, "filter", {"process": "move *.mkv enc{choose:4}/{parent}/{name}"})
        self.assertEqual(problems(stack), [
            "filter's enc{choose:4} chooses enc3, which no hopper takes from (enc0, enc1, enc2): "
            "add one, or choose from fewer"])
        edits.change_hopper(stack, "filter", {"process": "move *.mkv enc{choose:2}/{parent}/{name}"})
        self.assertEqual(problems(stack), ["filter has no move rule into its branch enc2, so nothing reaches it"])

    def test_fan_out_from_a_hopper_already_feeding_one(self):
        stack = movies_stack()
        edits.add_hopper(stack, "shorts", MOVIES)
        edits.connect(stack, "filter", "movies")
        with self.assertRaises(EditError):              # movies watches all of filter's output
            edits.connect(stack, "filter", "shorts", branch="short")
        with self.assertRaises(EditError):              # and a second series connection would take it away
            edits.connect(stack, "filter", "shorts")
        edits.connect(stack, "filter", "movies", branch="long")     # movies to a branch first
        edits.connect(stack, "filter", "shorts", branch="short")
        edits.change_hopper(stack, "filter", {"process": "move *.mkv long/{name} *.mp4 short/{name}"})
        self.assertEqual(problems(stack), [])

    def test_fan_out_in_one_step(self):
        # What dragging a second line from a hopper's output does: everyone it
        # feeds, the new one too, gets a branch named after them.
        stack = movies_stack()
        edits.add_hopper(stack, "shorts", MOVIES)
        edits.connect(stack, "filter", "movies")
        edits.fan_out(stack, "filter", "shorts")
        self.assertEqual(stack.hopper("movies").input, f"{PASS}/filter/movies")
        self.assertEqual(stack.hopper("shorts").input, f"{PASS}/filter/shorts")
        edits.add_hopper(stack, "trailers", MOVIES)
        edits.fan_out(stack, "filter", "trailers")                    # a third branch
        self.assertEqual(stack.hopper("trailers").input, f"{PASS}/filter/trailers")
        self.assertEqual(stack.hopper("movies").input, f"{PASS}/filter/movies")
        # filter's own move kept its *.mkv (as they arrived: last) and gained a
        # rule into each branch, globs left to type
        self.assertEqual(stack.hopper("filter").process,
                         'move\n"" movies/{name}\n"" shorts/{name}\n"" trailers/{name}\n*.mkv')
        self.assertIn("filter's rule into trailers/{name} has no globs yet, so it moves nothing: "
                      "type them in its form", problems(stack))
        edits.change_hopper(stack, "filter", {"process": "move *.mkv movies/{name} *.mp4 shorts/{name} "
                                                         "*trailer* trailers/{name}"})
        self.assertEqual(problems(stack), [])

    def test_fan_out_from_a_hopper_feeding_none(self):
        stack = movies_stack()
        edits.fan_out(stack, "filter", "movies")
        self.assertEqual(stack.hopper("movies").input, f"{PASS}/filter/movies")

    def test_fan_out_gives_a_splitter_with_no_processor_move_rules_into_its_branches(self):
        stack = edits.new_stack("films", "films.yaml")
        edits.add_hopper(stack, "split", MOVIES, input=f"{MOVIES}/_download")
        edits.add_hopper(stack, "movies", MOVIES, output=f"{MOVIES}/sorted")
        edits.add_hopper(stack, "shorts", MOVIES, output=f"{MOVIES}/shorts")
        edits.connect(stack, "split", "movies")
        said = edits.fan_out(stack, "split", "shorts")
        self.assertEqual(said, "shorts deletes what it takes from split/shorts; "
                               "give split move rules into movies, shorts")
        self.assertEqual(stack.hopper("split").process, 'move\n"" movies/{name}\n"" shorts/{name}')
        text = write_stack(stack)
        self.assertIn('      HOPPER_PROCESS: |-\n        move\n        "" movies/{name}\n'
                      '        "" shorts/{name}\n', text)
        self.assertEqual(read_stack(text).hopper("split").words,
                         ["move", "", "movies/{name}", "", "shorts/{name}"])
        self.assertIsNone(compose_problem(text, STACKS / "nas"))

    def test_fan_out_from_none_writes_move_rules(self):
        stack = movies_stack()
        edits.change_hopper(stack, "filter", {"process": "none"})
        edits.fan_out(stack, "filter", "movies")
        self.assertEqual(stack.hopper("filter").process, 'move\n"" movies/{name}')

    def test_fan_out_leaves_a_processor_alone(self):
        # A processor may name files itself: you have a plan for it.
        stack = movies_stack()
        edits.change_hopper(stack, "filter", {"process": "http://gitea/hopper/sorter.git --sort"})
        edits.add_hopper(stack, "shorts", MOVIES)
        edits.connect(stack, "filter", "movies")
        self.assertEqual(edits.fan_out(stack, "filter", "shorts"),
                         "shorts deletes what it takes from filter/shorts")       # no move rules
        self.assertEqual(stack.hopper("filter").process, "http://gitea/hopper/sorter.git --sort")

    def test_fan_out_keeps_a_catch_all_last_and_rules_already_there(self):
        stack = movies_stack()
        edits.change_hopper(stack, "filter", {"process": "copy *.mkv movies/{name} '{parent}/{name}'"})
        edits.fan_out(stack, "filter", "movies")         # movies has its rule already
        self.assertEqual(stack.hopper("filter").process, "copy *.mkv movies/{name} '{parent}/{name}'")
        edits.add_hopper(stack, "shorts", MOVIES)
        edits.fan_out(stack, "filter", "shorts")
        self.assertEqual(stack.hopper("filter").process,
                         'copy\n*.mkv movies/{name}\n"" shorts/{name}\n{parent}/{name}')

    def test_change_a_hoppers_own_settings(self):
        stack = movies_stack()
        edits.change_hopper(stack, "movies", {"output": f"{MOVIES}/library", "process": "  . TheMovieDB  ",
                                              "postprocess": ""})
        movies = stack.hopper("movies")
        self.assertEqual((movies.output, movies.process, movies.postprocess),
                         (f"{MOVIES}/library", ". TheMovieDB", None))
        edits.change_hopper(stack, "movies", {"output": " "})        # blank: hopper's default
        self.assertIsNone(movies.output)
        with self.assertRaises(EditError):
            edits.change_hopper(stack, "movies", {"name": "films"})   # not here: its data is under it
        with self.assertRaises(KeyError):
            edits.change_hopper(stack, "nobody", {"output": "x"})

    def test_a_changed_output_breaks_the_pipe_and_says_so(self):
        stack = movies_stack()
        edits.connect(stack, "filter", "movies")
        edits.change_hopper(stack, "filter", {"output": f"{MOVIES}/elsewhere"})
        self.assertEqual(stack.hopper("movies").input, f"{PASS}/filter")    # untouched
        self.assertTrue(any("broken" in message or "nothing fills" in message for message in problems(stack)),
                        problems(stack))

    def test_fan_in_through_a_chain_folder(self):
        stack = movies_stack()
        edits.add_hopper(stack, "encode", MOVIES, input=f"{MOVIES}/_encode")
        edits.connect(stack, "filter", "movies")
        edits.connect(stack, "encode", "movies")
        into = f"{MOVIES}/.hopperyard/films/into/movies"
        self.assertEqual([stack.hopper(n).output for n in ("filter", "encode")], [into, into])
        self.assertEqual(stack.hopper("movies").input, into)
        self.assertEqual(problems(stack), [])

    def test_fan_in_into_a_real_folder(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        edits.add_hopper(stack, "camera", MOVIES, input=f"{MOVIES}/_camera")
        edits.connect(stack, "camera", "movies")
        self.assertEqual(stack.hopper("camera").output, f"{MOVIES}/_download")
        self.assertEqual(stack.hopper("movies").input, f"{MOVIES}/_download")    # unchanged
        self.assertEqual(problems(stack), [])

    def test_changing_an_output_breaks_the_pipe_and_connecting_mends_it(self):
        stack = read_stack(stack_text("made/chain.yaml"))
        stack.hopper("filter").output = "sorted"
        self.assertEqual(len(problems(stack)), 1)
        self.assertIn("encode watches", problems(stack)[0])
        edits.connect(stack, "filter", "encode")
        self.assertEqual(problems(stack), [])

    def test_a_hopper_already_feeding_one_isnt_taken_away_by_fan_in(self):
        stack = read_stack(stack_text("made/chain.yaml"))       # filter -> encode -> movies
        edits.add_hopper(stack, "camera", MOVIES, input=f"{MOVIES}/_camera")
        before = [h.settings() for h in stack.hoppers]
        with self.assertRaises(EditError):              # filter already feeds encode
            edits.connect(stack, "filter", "camera")
        self.assertEqual([h.settings() for h in stack.hoppers], before)

    def test_what_connect_refuses(self):
        unnamed = read_stack(stack_text("nas/movies.yaml") + stack_text("nas/tv.yaml").replace("services:\n", ""))
        with self.assertRaises(EditError):              # no name: no namespace for its chain folders
            edits.connect(unnamed, "movies", "tv")
        stack = read_stack(stack_text("nas/media.yaml"))
        with self.assertRaises(EditError):
            edits.connect(stack, "movies", "movies")
        with self.assertRaises(EditError):              # tv doesn't mount the movies share
            edits.connect(stack, "movies", "tv")
        fanout = read_stack(stack_text("made/fanout.yaml"))
        edits.add_hopper(fanout, "more", "/volume2/books", input="/volume2/books/_more")
        with self.assertRaises(EditError):              # a branch takes no second feeder
            edits.connect(fanout, "more", "ebooks")
        with self.assertRaises(EditError):
            edits.connect(fanout, "split", "more", branch="a/b")


if __name__ == "__main__":
    unittest.main()


class DeleteFromTheYardTests(unittest.TestCase):
    """A hopper fed from a chain folder deletes what it takes there (decided
    2026-12-04): intermediate products, made again by running the pipeline."""

    def test_connected_in_series_it_deletes(self):
        stack = movies_stack()
        self.assertEqual(edits.connect(stack, "filter", "movies"), "movies deletes what it takes from pass/filter")
        self.assertEqual(stack.hopper("movies").postprocess, "delete")
        self.assertIsNone(stack.hopper("filter").postprocess)              # its input is _download: kept
        self.assertIsNone(edits.connect(stack, "filter", "movies"))         # already: nothing more

    def test_its_steps_are_kept_and_delete_comes_last(self):
        for written, after in ((None, "delete"), ("none", "delete"), ("notify", "notify; delete"),
                               ("cleanup *.nfo; notify", "cleanup *.nfo;\nnotify;\ndelete"),
                               ("notify; delete *.mkv", "notify; delete *.mkv")):
            with self.subTest(written=written):
                stack = movies_stack()
                movies = stack.hopper("movies")
                movies.postprocess = written
                edits.connect(stack, "filter", "movies")
                self.assertEqual(movies.postprocess, after)

    def test_taken_off_by_hand_it_stays_off_until_connected_again(self):
        stack = movies_stack()
        edits.connect(stack, "filter", "movies")
        edits.change_hopper(stack, "movies", {"postprocess": "notify"})    # you want the copies
        self.assertEqual(problems(stack), [])                              # not a problem: your choice
        self.assertEqual(stack.hopper("movies").postprocess, "notify")

    def test_fed_through_a_real_folder_it_doesn_t(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        edits.add_hopper(stack, "subs", MOVIES)
        edits.connect(stack, "subs", "movies")                             # into movies' _download
        self.assertNotIn("delete", stack.hopper("movies").postprocess)


class JoinFoldersTests(unittest.TestCase):
    """A line from one folder to another: a new move hopper between them."""

    def test_a_line_between_two_folders_is_a_move_hopper(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        hopper = edits.join_folders(stack, f"{MOVIES}/_extras", f"{MOVIES}/sorted", "move-sorted")
        self.assertEqual((hopper.input, hopper.output, hopper.process),
                         (f"{MOVIES}/_extras", f"{MOVIES}/sorted", 'move\n"" {parent}/{name}'))
        self.assertEqual([share.path.name for share in hopper.shares], ["movies"])
        self.assertEqual(problems(stack), ["move-sorted's rule into {parent}/{name} has no globs yet, "
                                           "so it moves nothing: type them in its form"])
        self.assertIsNone(compose_problem(write_stack(stack), STACKS / "nas"))

    def test_what_joining_folders_refuses(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        for source, sink, why in (
                (f"{MOVIES}/_download", f"{MOVIES}/extras", "movies already watches"),
                (f"{MOVIES}/a", "/volume2/tv/a", "can't cross shares"),
                ("/volume9/x/a", f"{MOVIES}/b", "isn't inside one of the stack's shares"),
                (f"{MOVIES}/.hopperyard/media/pass/x", f"{MOVIES}/b", "keeps for itself"),
                (f"{MOVIES}/a", f"{MOVIES}/a", "can't feed itself")):
            with self.subTest(source=source), self.assertRaisesRegex(EditError, why):
                edits.join_folders(stack, source, sink, "joiner")
        with self.assertRaisesRegex(EditError, "already has a service called movies"):
            edits.join_folders(stack, f"{MOVIES}/a", f"{MOVIES}/b", "movies")
