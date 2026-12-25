"""moves: what the board does to a stack, from a new one to fan-out and fan-in.

Each test checks the hoppers' fields a move leaves, that the stack then has no problems (or the one expected),
and, where a file is written, that compose accepts it.
"""
import unittest
from dataclasses import replace

from helpers import HEAD, STACKS, changed_lines, compiled, compose_problem, stack_text

from hop import rules, yaml
from hop.compose import ComposeFile
from hop.moves import MoveError, Moves
from hopper.spec import contract, graph
from hopper.spec.design import Design

MOVIES = "/volume2/movies"
PIPES = f"{MOVIES}/.hopperstack/films"         # the test stack is called films


def problems(moves):
    return [problem.message for problem in rules.check(moves.stack, {})]


def films() -> Moves:
    """Two hoppers in the movies share: filter watching _download, and movies with no input yet."""
    moves = Moves(Design("films"))
    moves.add("filter", MOVIES, input=f"{MOVIES}/_download", process=command("move *.mkv"))
    moves.add("movies", MOVIES, output=f"{MOVIES}/sorted")
    return moves


def file(name: str) -> Moves:
    return Moves(yaml.read(stack_text(name)).design)


def command(line: str) -> dict:
    """A processor, as it's typed."""
    stack, wrong = yaml.typed(Design("s", ({"name": "a"},)), "a", {"HOPPER_PROCESS": line})
    assert not wrong, wrong
    return stack.hoppers[0]["process"]


def runs(moves, name):
    return yaml.process_line(moves.items[name]["process"])


def steps(moves, name):
    return yaml.steps_lines(moves.items[name].get("postprocess", []))


def feeds(moves):
    return sorted(graph.feeds(graph.to_graph(moves.stack)).edges)


class StackTests(unittest.TestCase):
    def test_the_stack_it_s_given_isn_t_changed(self):
        stack = films().stack
        before = str(stack)
        moves = Moves(stack)
        moves.connect("filter", "movies")
        self.assertEqual(str(stack), before)
        self.assertNotEqual(moves.stack, stack)

    def test_its_name(self):
        moves = Moves(Design(""))
        with self.assertRaisesRegex(MoveError, "must be lower-case"):
            moves.name_stack("Films!")
        with self.assertRaisesRegex(MoveError, "name the stack first"):
            moves.add("a", MOVIES)
        moves.name_stack("media")
        self.assertEqual(moves.stack.name, "media")
        moves.add("a", MOVIES, input=f"{MOVIES}/in")
        with self.assertRaisesRegex(MoveError, "already called media"):
            moves.name_stack("films")
        unnamed = file("nas/books.yaml")
        unnamed.name_stack("media")
        self.assertTrue(yaml.write(unnamed.stack, onto=stack_text("nas/books.yaml")).startswith("name: media\n"))


class HopperTests(unittest.TestCase):
    def test_a_new_one_is_written_like_the_others(self):
        text, moves = stack_text("nas/media.yaml"), file("nas/media.yaml")
        moves.add("camera", MOVIES, input=f"{MOVIES}/_camera", output="sorted", process=command('move "{date}/{name}"'),
                  postprocess=[{"kind": "standard", "name": "notify"}])
        after = yaml.write(moves.stack, onto=text)
        self.assertIsNone(compose_problem(after, STACKS / "nas"))
        removed, added = changed_lines(text, after)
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
            "      HOPPER_PROCESS: |-",
            "        move",
            "        {date}/{name}",
            "      HOPPER_POSTPROCESS: notify",
            "    volumes:",
            "      - /var/run/docker.sock:/var/run/docker.sock",
            "      - /volume1/docker/hopper/media/camera/data:/data",
            "      - /volume2/movies:/volume2/movies",
        ])

    def test_one_with_no_folder_yet_says_what_share_it_s_in(self):
        moves = films()
        moves.add("later", MOVIES)
        text = yaml.write(moves.stack)
        self.assertEqual(ComposeFile(text).volumes("later")[2:], [(MOVIES, MOVIES)])
        self.assertEqual(yaml.read(text).shares["later"], [MOVIES])
        again = Moves(yaml.read(text).design)
        again.connect("filter", "later")
        after = yaml.write(again.stack, onto=text)
        self.assertEqual(ComposeFile(after).volumes("later")[2:], [(MOVIES, MOVIES)])           # mounted once
        self.assertNotIn("volumes", yaml.read(after).design.hoppers[2]["docker"])               # for its folders' sake now

    def test_what_s_refused(self):
        for name, share, watched in (("Bad", MOVIES, None), ("movies", MOVIES, None), ("x", MOVIES, "/volume2/tv/_download")):
            with self.subTest(name=name), self.assertRaises(MoveError):
                file("nas/media.yaml").add(name, share, input=watched)
        moves = films()
        for work in (lambda: moves.change("nobody", {}), lambda: moves.remove("nobody"), lambda: moves.connect("filter", "nobody"),
                     lambda: moves.point("movies", "side", "/x"), lambda: moves.change("movies", {"name": "films"})):
            with self.assertRaises(MoveError):
                work()

    def test_removed_it_leaves_a_broken_pipe(self):
        moves = file("made/chain.yaml")
        moves.remove("encode")
        self.assertEqual(len(problems(moves)), 1)
        self.assertIn("movies watches /volume2/movies/.hopperstack/chain/movies, which nothing fills", problems(moves)[0])

    def test_its_own_fields(self):
        moves = films()
        moves.change("movies", {"output": f"{MOVIES}/library", "process": command("all"), "postprocess": None})
        self.assertEqual((moves.items["movies"]["output"], runs(moves, "movies")), (f"{MOVIES}/library", "all"))
        moves.change("movies", {"output": None})                        # left to hopper
        self.assertNotIn("output", moves.items["movies"])

    def test_a_folder_beside_its_input_stays_where_it_is(self):
        """Fed by a pipe it's beside another folder: sorted would be somewhere else."""
        moves = films()
        moves.change("movies", {"input": f"{MOVIES}/new/in", "output": "sorted", "workspace": ".work"})
        moves.connect("filter", "movies")
        self.assertEqual(moves.items["filter"]["output"], f"{MOVIES}/new/in")       # a folder somebody named: it stays
        moves.connect_aside("filter", "movies")
        self.assertEqual((moves.items["movies"]["output"], moves.items["movies"]["workspace"]), (f"{MOVIES}/new/sorted", f"{MOVIES}/new/.work"))

    def test_a_line_to_a_folder(self):
        moves = films()
        self.assertFalse(moves.point("filter", "input", f"{MOVIES}/_download/"))        # it does already
        self.assertTrue(moves.point("filter", "unprocessed", f"{MOVIES}/_unsorted"))
        self.assertEqual(moves.items["filter"]["unprocessed"], f"{MOVIES}/_unsorted")


class FolderTests(unittest.TestCase):
    """Folders that nothing uses yet."""

    def test_there_until_a_line_joins_it(self):
        moves = films()
        moves.add_folder(f"{MOVIES}/extras")
        self.assertEqual(moves.stack.unattached_folders, (f"{MOVIES}/extras",))
        moves.point("movies", "unprocessed", f"{MOVIES}/extras")
        self.assertEqual(moves.stack.unattached_folders, ())

    def test_taken_off_again(self):
        moves = films()
        moves.add_folder(f"{MOVIES}/extras")
        moves.drop_folder(f"{MOVIES}/extras")
        self.assertEqual(moves.stack.unattached_folders, ())
        with self.assertRaisesRegex(MoveError, "there's no folder /x on the board"):
            moves.drop_folder("/x")
        with self.assertRaisesRegex(MoveError, "is joined to a hopper"):
            moves.drop_folder(f"{MOVIES}/sorted")

    def test_what_s_refused(self):
        moves = films()
        for folder, why in (("extras", "isn't a full path"), (f"{MOVIES}/../x", "isn't a full path"), ("/volume9/x/a", "isn't inside one of the stack's shares"),
                            (MOVIES, "isn't inside one"), (f"{MOVIES}/.hopper/x", "hidden folder"), (f"{MOVIES}/_download", "on the board already")):
            with self.subTest(folder), self.assertRaisesRegex(MoveError, why):
                moves.add_folder(folder)
        with self.assertRaisesRegex(MoveError, "none yet: add a hopper first"):
            Moves(Design("s")).add_folder(f"{MOVIES}/x")


class ConnectTests(unittest.TestCase):

    def test_in_series(self):
        moves = films()
        moves.connect("filter", "movies")
        self.assertEqual((moves.items["filter"]["output"], moves.items["movies"]["input"]), (f"{PIPES}/movies",) * 2)
        self.assertEqual(problems(moves), [])
        text = yaml.write(moves.stack)
        written = ComposeFile(text).environment("movies")
        self.assertEqual(written["HOPPER_UNPROCESSED"], f"{MOVIES}/_unprocessed")    # outside .hopperstack
        self.assertEqual(written["HOPPER_WORKSPACE"], f"{MOVIES}/.hopper/movies")    # in hopper's own .hopper
        self.assertIsNone(compose_problem(text, STACKS / "nas"))

    def test_the_same_as_hop_s_pipe(self):
        """A line on the board and a | in a .hop are one thing."""
        moves = Moves(compiled(HEAD + "$odd = $root(odd)\n#a = (@move)\n#b = (@move +notify)\n$in > #a 2> $odd\n#b > $out\n").stack.design)
        moves.connect("a", "b")
        self.assertEqual(moves.stack, compiled(HEAD + "$odd = $root(odd)\n#a = (@move)\n#b = (@move +notify)\n$in > #a 2> $odd\n#a | #b > $out\n").stack.design)
        moves = Moves(compiled(HEAD + "$odd = $root(odd)\n#a = (@move)\n#b = (@move)\n$in > #a > $out\n#b > $out 2> $odd\n").stack.design)
        moves.connect_aside("a", "b")
        self.assertEqual(moves.stack, compiled(HEAD + "$odd = $root(odd)\n#a = (@move)\n#b = (@move)\n$in > #a > $out\n#a 2| #b > $out 2> $odd\n").stack.design)

    def test_in_a_file_with_a_variable_for_its_share(self):
        text = stack_text("hop/tv-aside.yaml")
        moves = file("hop/tv-aside.yaml")
        moves.add("check", "${TV}", input="${TV}/_check")
        moves.connect("check", "anime")
        self.assertEqual(moves.items["check"]["output"], "${TV}/.hopperstack/tv-aside/anime")
        after = yaml.write(moves.stack, onto=text)
        self.assertEqual(changed_lines(text, after)[0], [])
        self.assertIn("      HOPPER_OUTPUT: ${TV:-/volume2/tv}/.hopperstack/tv-aside/anime\n", after)

    def test_inserting_a_hopper_in_front_of_another(self):
        text, moves = stack_text("nas/media.yaml"), file("nas/media.yaml")
        moves.add("filter", MOVIES, process=command("move *.mkv *.mp4"))
        moves.insert("filter", "movies")
        new, movies = moves.items["filter"], moves.items["movies"]
        chain = f"{MOVIES}/.hopperstack/media/movies"
        self.assertEqual((new["input"], new["output"], new["unprocessed"]), (f"{MOVIES}/_download", chain, f"{MOVIES}/_unsorted"))
        self.assertEqual((movies["input"], movies["output"], movies["unprocessed"]), (chain, "sorted", "_unsorted"))        # where they were
        self.assertEqual(problems(moves), [])
        removed, added = changed_lines(text, yaml.write(moves.stack, onto=text))
        self.assertEqual(removed, ["      HOPPER_INPUT: /volume2/movies/_download",
                                   "      HOPPER_POSTPROCESS: >-",
                                   "        ${POSTPROCESSORS}/jellyfin.git"])
        self.assertIn("      HOPPER_INPUT: /volume2/movies/.hopperstack/media/movies", added)
        self.assertIn("      HOPPER_WORKSPACE: /volume2/movies/.hopper/movies", added)
        # movies is fed by a pipe now: it deletes what it takes, its steps one a line
        self.assertEqual(steps(moves, "movies"), "cleanup;\nnotify;\n${POSTPROCESSORS}/jellyfin.git;\ndelete")
        self.assertIn("      HOPPER_POSTPROCESS: |-", added)

    def test_a_changed_output_breaks_the_pipe_and_connecting_mends_it(self):
        moves = films()
        moves.connect("filter", "movies")
        moves.change("filter", {"output": f"{MOVIES}/elsewhere"})
        self.assertEqual(moves.items["movies"]["input"], f"{PIPES}/movies")     # untouched
        self.assertEqual(len(problems(moves)), 1)
        self.assertIn("nothing fills", problems(moves)[0])
        moves.connect("filter", "movies")
        self.assertEqual(problems(moves), [])

    def test_fan_in_through_a_pipe(self):
        moves = films()
        moves.add("encode", MOVIES, input=f"{MOVIES}/_encode")
        moves.connect("filter", "movies")
        moves.connect("encode", "movies")
        into = f"{PIPES}/movies"                                             # where it was already
        self.assertEqual([moves.items[name]["output"] for name in ("filter", "encode")], [into, into])
        self.assertEqual(moves.items["movies"]["input"], into)
        self.assertEqual(problems(moves), [])

    def test_fan_in_into_a_folder_somebody_named(self):
        moves = file("nas/media.yaml")
        moves.add("camera", MOVIES, input=f"{MOVIES}/_camera")
        self.assertIsNone(moves.connect("camera", "movies"))
        self.assertEqual((moves.items["camera"]["output"], moves.items["movies"]["input"]), (f"{MOVIES}/_download",) * 2)
        self.assertNotIn("delete", steps(moves, "movies"))
        self.assertEqual(problems(moves), [])

    def test_one_that_feeds_another_isn_t_taken_away(self):
        moves = file("made/chain.yaml")                                      # filter -> encode -> movies
        moves.add("camera", MOVIES, input=f"{MOVIES}/_camera")
        before = moves.stack
        with self.assertRaisesRegex(MoveError, "filter already feeds encode"):
            moves.connect("filter", "camera")
        self.assertEqual(moves.stack, before)

    def test_what_s_refused(self):
        unnamed = Moves(replace(films().stack, name=""))
        with self.assertRaisesRegex(MoveError, "name the stack first"):
            unnamed.connect("filter", "movies")
        with self.assertRaisesRegex(MoveError, "can't feed itself"):
            films().connect("movies", "movies")
        nowhere = Moves(Design("s", ({"name": "a"}, {"name": "b"})))
        with self.assertRaisesRegex(MoveError, "works in no share yet"):
            nowhere.connect("a", "b")

    def test_what_s_set_aside_and_what_s_placed_can_t_go_to_one_folder(self):
        moves = films()
        moves.connect_aside("filter", "movies")
        self.assertEqual(moves.items["filter"]["unprocessed"], f"{PIPES}/movies")
        with self.assertRaisesRegex(MoveError, "sets aside"):
            moves.connect("filter", "movies")

    def test_one_that_puts_its_files_in_another_share(self):
        """It works in that one, since files are moved there by being renamed. The rules say how they get across."""
        moves = Moves(Design("s"))
        moves.add("take", MOVIES, input=f"{MOVIES}/_in")
        moves.add("tv", "/volume2/tv", output="/volume2/tv/sorted")
        moves.connect("take", "tv")
        tv = moves.items["tv"]
        self.assertEqual((tv["input"], tv["workspace"], tv["unprocessed"]),
                         (f"{MOVIES}/.hopperstack/s/tv", "/volume2/tv/.hopper/tv", "/volume2/tv/_unprocessed"))
        self.assertEqual([problem.level for problem in rules.check(moves.stack, {})], ["warning"])


class InsertTests(unittest.TestCase):

    def test_in_front_of_one_that_s_fed_by_others(self):
        """Its pipe has its name, so what fed it now feeds the newcomer's."""
        moves = file("made/fanin.yaml")                                      # filter, encode -> movies
        moves.add("check", MOVIES, process=command("move *.mkv"))
        moves.insert("check", "movies")
        where = f"{MOVIES}/.hopperstack/fanin"
        self.assertEqual({name for name, item in moves.items.items() if item.get("output") == f"{where}/check"}, {"filter", "encode"})
        self.assertEqual((moves.items["check"]["input"], moves.items["check"]["output"]), (f"{where}/check", f"{where}/movies"))
        self.assertEqual(steps(moves, "check"), "delete")
        self.assertEqual(problems(moves), [])

    def test_in_front_of_a_splitter_s_taker(self):
        moves = file("made/fanout.yaml")
        moves.add("tidy", "/volume2/books", process=command("move *.epub"))
        moves.insert("tidy", "ebooks")
        self.assertIn("tidy/{name}", runs(moves, "split"))
        self.assertNotIn("ebooks/{name}", runs(moves, "split"))
        self.assertEqual(feeds(moves), [("split", "audiobooks"), ("split", "tidy"), ("tidy", "ebooks")])
        self.assertEqual(problems(moves), [])


class FanOutTests(unittest.TestCase):

    def test_a_line_to_a_second_one(self):
        """Everyone it feeds, the new one too, gets a branch named after them."""
        moves = films()
        moves.add("shorts", MOVIES)
        moves.connect("filter", "movies")
        with self.assertRaisesRegex(MoveError, "already feeds movies"):       # a second series connection would take it away
            moves.connect("filter", "shorts")
        moves.fan_out("filter", "shorts")
        moves.add("trailers", MOVIES)
        moves.fan_out("filter", "trailers")                                  # a third branch
        self.assertEqual(moves.items["filter"]["output"], PIPES)             # the stack's own folder, that holds them all
        self.assertEqual([moves.items[name]["input"] for name in ("movies", "shorts", "trailers")],
                         [f"{PIPES}/{name}" for name in ("movies", "shorts", "trailers")])
        # its own *.mkv stays, last (as they arrived), after a rule into each branch, its globs left to type
        self.assertEqual(runs(moves, "filter"), 'move\n"" movies/{name}\n"" shorts/{name}\n"" trailers/{name}\n*.mkv')
        self.assertIn("filter's rule into trailers/{name} has no globs yet, so it moves nothing: type them in its form", problems(moves))
        moves.change("filter", {"process": command("move *.mkv movies/{name} *.mp4 shorts/{name} *trailer* trailers/{name}")})
        self.assertEqual(problems(moves), [])
        moves.change("filter", {"process": command("move *.mkv long/{name} *.mp4 shorts/{name} *trailer* trailers/{name}")})
        self.assertEqual(problems(moves), [
            f"movies watches {PIPES}/movies, which nothing fills any more: connect it to the hopper that should feed it, or give "
            "filter a move rule into movies",
            "filter moves *.mkv to long/{name}, outside its branches (movies, shorts, trailers), where no hopper takes them"])

    def test_a_splitter_and_a_plain_chain_in_one_stack(self):
        """Their pipes are side by side, all inside the splitter's output: it feeds only its own."""
        moves = films()
        for name in ("shorts", "encode", "library"):
            moves.add(name, MOVIES, output=f"{MOVIES}/{name}")
        moves.change("encode", {"input": f"{MOVIES}/_encode"})
        moves.fan_out("filter", "movies")
        moves.fan_out("filter", "shorts")
        moves.connect("encode", "library")
        moves.change("filter", {"process": command("move *.mkv movies/{name} *.mp4 shorts/{name}")})
        self.assertEqual(problems(moves), [])
        self.assertEqual(feeds(moves), [("encode", "library"), ("filter", "movies"), ("filter", "shorts")])
        before = moves.stack
        self.assertIsNone(moves.connect("encode", "library"))                # connecting again changes nothing
        self.assertEqual(moves.stack, before)
        self.assertIsNone(compose_problem(yaml.write(moves.stack), STACKS / "nas"))

    def test_a_branch_takes_a_second_feeder(self):
        moves = films()
        moves.fan_out("filter", "movies")
        moves.add("camera", MOVIES, input=f"{MOVIES}/_camera")
        moves.connect("camera", "movies")
        self.assertEqual(moves.items["camera"]["output"], f"{PIPES}/movies")
        self.assertEqual((moves.items["filter"]["output"], moves.items["movies"]["input"]), (PIPES, f"{PIPES}/movies"))
        self.assertEqual(feeds(moves), [("camera", "movies"), ("filter", "movies")])

    def test_by_choose(self):
        """move's {choose:N} spreads releases over N branches: enc{choose:3} is enc0, enc1, enc2."""
        moves = films()
        moves.remove("movies")
        for number in range(3):
            moves.add(f"enc{number}", MOVIES, output=f"{MOVIES}/encoded")
            moves.fan_out("filter", f"enc{number}")
        moves.change("filter", {"process": command("move *.mkv enc{choose:3}/{parent}/{name}")})
        self.assertEqual(problems(moves), [])
        with self.assertRaisesRegex(MoveError, "spreads files over enc0 and others by a field"):
            moves.add("new", MOVIES)
            moves.insert("new", "enc0")

    def test_from_one_that_fills_a_folder_somebody_named(self):
        moves = films()
        moves.add("shorts", MOVIES)
        moves.point("filter", "output", f"{MOVIES}/_staged")
        moves.point("movies", "input", f"{MOVIES}/_staged")
        moves.add("camera", MOVIES, input=f"{MOVIES}/_camera", output=f"{MOVIES}/_staged")
        with self.assertRaisesRegex(MoveError, "camera fills /volume2/movies/_staged too"):
            moves.fan_out("filter", "shorts")                                # movies would leave camera's files behind
        moves.remove("camera")
        moves.fan_out("filter", "shorts")
        self.assertEqual((moves.items["filter"]["output"], moves.items["movies"]["input"]), (PIPES, f"{PIPES}/movies"))

    def test_the_rules_it_s_given(self):
        for before, after, takers in (
                (None, 'move\n"" movies/{name}', ("movies",)),
                ("none", 'move\n"" movies/{name}', ("movies",)),
                ("all", 'move\n"" movies/{name}\n*', ("movies",)),
                ("copy *.mkv movies/{name} '{parent}/{name}'", "copy\n*.mkv movies/{name}\n{parent}/{name}", ("movies",)),       # it has its rule
                ("copy *.mkv movies/{name} '{parent}/{name}'", 'copy\n*.mkv movies/{name}\n"" shorts/{name}\n{parent}/{name}', ("movies", "shorts"))):
            with self.subTest(before, takers=takers):
                moves = films()
                moves.add("shorts", MOVIES)
                moves.change("filter", {"process": before and command(before)})
                for name in takers:
                    said = moves.fan_out("filter", name)
                self.assertEqual(runs(moves, "filter"), after)
        self.assertEqual(said, "shorts deletes what it takes; give filter move rules into shorts")

    def test_only_move_fans_out_into_the_stack_s_own_folder(self):
        """It holds every pipe of the stack, so what's put in it has to be known. Another processor writes into folders
        you name."""
        moves = films()
        moves.change("filter", {"process": command("http://gitea/hopper/sorter.git --sort")})
        moves.add("shorts", MOVIES)
        moves.connect("filter", "movies")
        before = moves.stack
        with self.assertRaisesRegex(MoveError, "filter runs sorter, which decides itself where files go"):
            moves.fan_out("filter", "shorts")
        self.assertEqual(moves.stack, before)
        moves.point("filter", "output", f"{MOVIES}/_split")
        for name in ("movies", "shorts"):
            moves.point(name, "input", f"{MOVIES}/_split/{name}")
        self.assertEqual(problems(moves), [])
        self.assertEqual(feeds(moves), [("filter", "movies"), ("filter", "shorts")])

    def test_one_set_to_none_feeds_nobody(self):
        moves = films()
        moves.fan_out("filter", "movies")
        moves.change("filter", {"process": command("none")})
        self.assertEqual(problems(moves), [
            f"movies watches {PIPES}/movies, which nothing fills any more: connect it to the hopper that should feed it, or give "
            "filter a move rule into movies"])


class DeleteTests(unittest.TestCase):
    """A hopper fed by a pipe deletes what it takes there (decided 2026-12-04): intermediate products, made again by
    running the pipeline."""

    def test_connected_in_series_it_deletes(self):
        moves = films()
        self.assertEqual(moves.connect("filter", "movies"), "movies deletes what it takes")
        self.assertEqual(steps(moves, "movies"), "delete")
        self.assertEqual(steps(moves, "filter"), "")                         # its input is _download: kept
        self.assertIsNone(moves.connect("filter", "movies"))                 # already: nothing more

    def test_its_steps_are_kept_and_delete_comes_last(self):
        for written, after in ((None, "delete"), ("none", "delete"), ("notify", "notify; delete"),
                               ("cleanup *.nfo; notify", "cleanup *.nfo;\nnotify;\ndelete"),
                               ("notify; delete *.mkv", "notify;\ndelete *.mkv")):
            with self.subTest(written=written):
                moves = Moves(yaml.typed(films().stack, "movies", {contract.POSTPROCESS: written})[0])
                for step in moves.items["movies"].get("postprocess", []):
                    step["timeout_seconds"] = 9
                moves.connect("filter", "movies")
                self.assertEqual(steps(moves, "movies"), after)
                if written not in (None, "none"):
                    self.assertEqual({step["timeout_seconds"] for step in moves.items["movies"]["postprocess"]}, {9})

    def test_taken_off_by_hand_it_stays_off(self):
        moves = films()
        moves.connect("filter", "movies")
        moves.change("movies", {"postprocess": [{"kind": "standard", "name": "notify"}]})       # you want the copies
        self.assertEqual(problems(moves), [])                              # not a problem: your choice


class JoinTests(unittest.TestCase):
    """A line from one folder to another: a new hopper between them."""

    def test_it_moves_files(self):
        text, moves = stack_text("nas/media.yaml"), file("nas/media.yaml")
        moves.join_folders(f"{MOVIES}/_extras", f"{MOVIES}/sorted", "move-sorted")
        self.assertEqual((moves.items["move-sorted"]["input"], moves.items["move-sorted"]["output"], runs(moves, "move-sorted")),
                         (f"{MOVIES}/_extras", f"{MOVIES}/sorted", 'move\n"" {parent}/{name}'))
        self.assertEqual(problems(moves), ["move-sorted's rule into {parent}/{name} has no globs yet, so it moves nothing: type "
                                           "them in its form"])
        self.assertIsNone(compose_problem(yaml.write(moves.stack, onto=text), STACKS / "nas"))

    def test_what_s_refused(self):
        moves = file("nas/media.yaml")
        for source, sink, why in (
                (f"{MOVIES}/_download", f"{MOVIES}/extras", "movies already watches"),
                ("/volume9/x/a", f"{MOVIES}/b", "isn't inside one of the stack's shares"),
                (f"{MOVIES}/b", "/volume9/x/a", "isn't inside one of the stack's shares"),
                (f"{MOVIES}/.hopperstack/media/x", f"{MOVIES}/b", "keeps for itself"),
                (f"{MOVIES}/a", f"{MOVIES}/a", "can't feed itself")):
            with self.subTest(source=source), self.assertRaisesRegex(MoveError, why):
                moves.join_folders(source, sink, "joiner")
        with self.assertRaisesRegex(MoveError, "already has a hopper called movies"):
            moves.join_folders(f"{MOVIES}/a", f"{MOVIES}/b", "movies")


if __name__ == "__main__":
    unittest.main()
