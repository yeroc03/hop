"""model: hoppers, and the folders and shares worked out from them."""
import unittest
from pathlib import PurePosixPath as P

from helpers import stack_text
from hopper_yard.model import Hopper, Mount, Share
from hopper_yard.translate import read_stack


def folders(name):
    return read_stack(stack_text(name)).folders()


class FolderTests(unittest.TestCase):

    def test_a_chain_of_three(self):
        found = folders("made/chain.yaml")
        roles = {str(path): folder.role for path, folder in found.items()}
        self.assertEqual(roles, {
            "/volume2/movies/_download": "source",
            "/volume2/movies/.hopperyard/chain/pass/filter": "passed through",
            "/volume2/movies/.hopperyard/chain/pass/encode": "passed through",
            "/volume2/movies/sorted": "sink",
            "/volume2/movies/_unsorted": "sink",
        })
        between = found[P("/volume2/movies/.hopperyard/chain/pass/filter")]
        self.assertEqual((between.filled_by, between.watched_by), (["filter"], ["encode"]))
        self.assertTrue(between.is_chain_folder)
        self.assertEqual(between.stack, "chain")
        self.assertEqual(found[P("/volume2/movies/_unsorted")].set_aside_by, ["filter", "encode", "movies"])

    def test_solid_when_named_dotted_when_a_default_or_a_handoff(self):
        found = folders("made/fanout.yaml")
        self.assertTrue(found[P("/volume2/books/_download")].named)
        self.assertTrue(found[P("/volume2/books/sorted")].named)
        self.assertFalse(found[P("/volume2/books/.hopperyard/fanout/pass/split")].named)
        self.assertFalse(found[P("/volume2/books/.hopperyard/fanout/pass/split/ebooks")].named)
        self.assertTrue(found[P("/volume2/books/_unprocessed")].named)    # ebooks names it
        unset = folders("nas/media.yaml")       # every folder there is named
        self.assertTrue(all(folder.named for folder in unset.values()))

    def test_a_default_folder_is_dotted(self):
        stack = read_stack(stack_text("made/fanin.yaml"))
        camera = stack.folders()[P("/volume2/movies/_unprocessed")]
        self.assertEqual((camera.set_aside_by, camera.named), (["camera"], False))

    def test_fan_out_branches_are_filled_by_the_splitter(self):
        found = folders("made/fanout.yaml")
        base = found[P("/volume2/books/.hopperyard/fanout/pass/split")]
        self.assertEqual((base.role, base.fans_out), ("fans out", True))
        for branch in ("ebooks", "audiobooks"):
            folder = found[P(f"/volume2/books/.hopperyard/fanout/pass/split/{branch}")]
            self.assertEqual((folder.filled_by, folder.watched_by, folder.role),
                             (["split"], [branch], "passed through"))

    def test_fan_in(self):
        found = folders("made/fanin.yaml")
        into = found[P("/volume2/movies/.hopperyard/fanin/into/movies")]
        self.assertEqual((into.filled_by, into.watched_by), (["filter", "encode"], ["movies"]))
        self.assertEqual(found[P("/volume2/movies/sorted")].filled_by, ["movies", "camera"])

    def test_a_broken_pipe_is_a_handoff_nothing_fills(self):
        found = folders("made/broken.yaml")
        pipe = found[P("/volume2/movies/.hopperyard/broken/pass/filter")]
        self.assertEqual((pipe.role, pipe.filled_by, pipe.is_chain_folder), ("source", [], True))

    def test_variables_are_kept_in_paths(self):
        found = folders("made/awkward.yaml")
        self.assertEqual(found[P("${MOVIES}/.hopperyard/awkward/pass/filter")].role, "passed through")

    def test_a_hopper_without_an_input_has_no_folders(self):
        self.assertEqual(read_stack("services: {}\n").folders(), {})
        hopper = Hopper(name="x", output="sorted")
        self.assertIsNone(hopper.output_folder)


class HopperTests(unittest.TestCase):

    def test_processors(self):
        chain = read_stack(stack_text("made/chain.yaml"))
        self.assertEqual(chain.hopper("encode").processor, "${PROCESSORS}/ffmpeg.git@v1.0")
        self.assertEqual(chain.hopper("filter").processor, "hopper's own move")
        self.assertEqual(chain.hopper("filter").arguments, ["*.mkv", "*.mp4"])
        model = read_stack(stack_text("hopper/compose.yaml"))
        self.assertEqual(model.hopper("movies").processor,
                         "${PROCESSORS:?set PROCESSORS}/filebot.git (unpinned)")
        self.assertEqual(model.hopper("movies").runs, "repo")
        self.assertEqual(Hopper(process="filebot x").processor, "unknown ('filebot')")
        self.assertEqual(Hopper(process="/volume1/dev/tv x").runs, "folder")
        self.assertEqual((Hopper().runs, Hopper().processor), ("unchosen", "hopper's own move"))

    def test_steps(self):
        chain = read_stack(stack_text("made/chain.yaml"))
        self.assertEqual(chain.hopper("movies").steps, [["cleanup"], ["notify"], ["${POSTPROCESSORS}/jellyfin.git"]])
        self.assertIsNone(chain.hopper("encode").steps)          # unset: no steps

    def test_shares(self):
        stack = read_stack(stack_text("nas/media.yaml"))
        self.assertEqual([share.name for share in stack.shares()], ["books", "movies", "music", "tv"])
        movies = stack.hopper("movies")
        self.assertEqual(movies.share, Share(P("/volume2/movies")))
        self.assertIsNone(movies.share_of(P("/volume2/tv/sorted")))
        hopper = Hopper(input="/v/in", mounts=[Mount("/var/run/docker.sock", "/var/run/docker.sock"),
                                               Mount("/x/data", "/data"), Mount("/v", "/v")])
        self.assertEqual(hopper.shares, [Share(P("/v"))])


if __name__ == "__main__":
    unittest.main()


class MountTests(unittest.TestCase):

    def test_a_trailing_slash_is_the_same_place(self):
        self.assertEqual(Mount("/volume2/movies/", "/volume2/movies/"), Mount("/volume2/movies", "/volume2/movies"))
        self.assertEqual(Mount("/", "/host").source, "/")

    def test_a_share_written_with_slashes_is_a_share(self):
        # compose config keeps the slash on the source and drops it from the target.
        one = Hopper(name="movies", input="/volume2/movies/_download",
                     mounts=[Mount("/volume2/movies/", "/volume2/movies")])
        self.assertEqual(one.shares, [Share(P("/volume2/movies"))])
        self.assertEqual(one.share, Share(P("/volume2/movies")))
