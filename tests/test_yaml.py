"""yaml: a compose file read into a .stack, and a .stack written into one.

The main promises: a file nobody changed comes back byte for byte, one thing changed is one value changed,
and a new file made from what was read is the same stack.
"""
import copy
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from helpers import STACKS, changed_lines, compose_problem, indent, stack_files, stack_text

from hop import yaml
from hop.compose import ComposeError, ComposeFile
from hopper.spec import design
from hopper.spec.design import Design

SHARE = "/volume2/lab"
ONE = """\
name: lab
services:
  take:
    image: {image}
    env_file: [stack.env]
    environment:
      HOPPER_NAME: take
      HOPPER_INPUT: ${{LAB:-/volume2/lab}}/_in
      HOPPER_OUTPUT: sorted
      {more}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ${{LAB:-/volume2/lab}}:${{LAB:-/volume2/lab}}
      - /volume1/docker/hopper/lab/take/data:/data
"""


def one(more="HOPPER_MAX_FILES: 25", image="hopper:1"):
    return ONE.format(more=more, image=image)


def read(text):
    return yaml.read(text).design


def hopper(text, name="take"):
    return next(item for item in read(text).hoppers if item["name"] == name)


def said(text, level=None):
    return [mistake.message for mistake in yaml.read(text).said if level in (None, mistake.level)]


def changed(text, name, **fields):
    """The stack in a file with some of one hopper's fields changed (None: taken out), and the file written with it."""
    was = read(text)
    items = [copy.deepcopy(item) for item in was.hoppers]
    for item in items:
        if item["name"] == name:
            item.update(fields)
    wanted = replace(was, hoppers=tuple({key: value for key, value in item.items() if value is not None} for item in items))
    return wanted, yaml.write(wanted, onto=text)


class ReadTests(unittest.TestCase):
    def test_a_hopper_is_all_there_and_only_what_s_said(self):
        self.assertEqual(json.loads(design.write(read(one()))), {
            "format": 1, "stack": "lab", "variables": {"LAB": "/volume2/lab"}, "hoppers": [{
                "name": "take", "input": "${LAB}/_in", "output": "sorted", "preprocess": {"max_files": 25},
                "docker": {"image": "hopper:1", "data": "/volume1/docker/hopper", "env_file": "stack.env"}}]})
        self.assertEqual(said(one()), [])

    def test_the_nas_stack(self):
        found = read(stack_text("nas/media.yaml"))
        self.assertEqual((found.name, [item["name"] for item in found.hoppers]), ("media", ["books", "movies", "music", "tv"]))
        self.assertEqual(found.variables, {"PROCESSORS": None, "POSTPROCESSORS": None})
        movies = found.hoppers[1]
        self.assertEqual(movies["process"], {"kind": "git", "location": "${PROCESSORS}/filebot.git", "arguments": [
            "TheMovieDB", "{ny} {vf}", "--file-filter", "f.video && minutes >= 3", "-non-strict"]})
        self.assertEqual([step.get("name") or step["location"] for step in movies["postprocess"]],
                         ["cleanup", "notify", "${POSTPROCESSORS}/jellyfin.git"])
        self.assertEqual(movies["docker"], {"image": "hopper:latest", "data": "/volume1/docker/hopper", "env_file": "stack.env",
                                            "container_name": "hopper-movies"})      # hop's own name would be hopper-media-movies

    def test_a_variable_is_by_name_and_its_default_beside(self):
        for more, value, variables in (
                ("LICENSE: ${KEY:?set it}", "${KEY}", {"KEY": None}), ("URL: gotify://host/${KEY}", "gotify://host/${KEY}", {"KEY": None}),
                ("URL: ${NONE:-http://here}", "${NONE}", {"NONE": "http://here"}), ("URL: ${NONE:-}", "${NONE}", {"NONE": ""}),
                ("FIXED: plain", "plain", {}), ("COST: $$5", "$5", {}), ("KEY:", "${KEY}", {})):
            with self.subTest(more):
                found = read(one(more))
                self.assertEqual(list(found.hoppers[0]["environment"].values()), [value])
                self.assertEqual({**found.variables}, {"LAB": "/volume2/lab", **variables})

    def test_one_default_for_a_variable_however_often_it_s_written(self):
        found = read(one("HOPPER_UNPROCESSED: ${LAB}/odd"))
        self.assertEqual((found.variables, found.hoppers[0]["unprocessed"]), ({"LAB": "/volume2/lab"}, "${LAB}/odd"))
        self.assertEqual(read(one("A: ${B} ${B:-c}")).variables["B"], "c")
        self.assertEqual(said(one("HOPPER_UNPROCESSED: ${LAB:-/volume3/lab}/odd")),
                         ["LAB has two defaults here, /volume2/lab and /volume3/lab, and a .stack has room for one"])

    def test_every_setting_is_in_its_place(self):
        found = hopper(one("HOPPER_STALLED_MINUTES: 45\n      HOPPER_TEMP_PATTERNS: '*.a *.b'\n      HOPPER_PROCESS: move\n"
                           "      HOPPER_MAX_ATTEMPTS: 3\n      HOPPER_POSTPROCESS: cleanup; notify\n"
                           "      HOPPER_POSTPROCESS_TIMEOUT_SECONDS: 9\n      HOPPER_QUIET_SECONDS: ${QUIET:-60}"))
        self.assertEqual(found["preprocess"], {"stalled_seconds": 2700, "temp_patterns": ["*.a", "*.b"], "quiet_seconds": "${QUIET}"})
        self.assertEqual(found["process"], {"kind": "standard", "name": "move", "max_attempts": 3})
        self.assertEqual([step["timeout_seconds"] for step in found["postprocess"]], [9, 9])

    def test_blank_is_unset(self):
        found = hopper(one("HOPPER_UNPROCESSED: ''\n      HOPPER_POSTPROCESS: none\n      HOPPER_SCAN_SECONDS: ' '"))
        self.assertEqual(set(found), {"name", "input", "output", "docker"})

    def test_what_docker_is_told_of_its_container(self):
        text = one("A: b") + "      - /volume1/keys:/keys:ro\n    restart: unless-stopped\n    init: true\n    mem_limit: 512m\n" \
                             "    labels: {who: '${WHO:-me}'}\n    container_name: hopper-lab-take\n"
        self.assertEqual(hopper(text)["docker"], {
            "image": "hopper:1", "data": "/volume1/docker/hopper", "env_file": "stack.env", "volumes": ["/volume1/keys:/keys:ro"],
            "mem_limit": "512m", "labels": {"who": "${WHO}"}})
        self.assertEqual(hopper(one().replace("lab/take/data", "mine"))["docker"]["volumes"], ["/volume1/docker/hopper/mine:/data"])

    def test_what_only_the_file_says(self):
        found = yaml.read(stack_text("hopper/compose.yaml"))
        self.assertEqual((found.web_ui, found.others), ("ui", []))
        self.assertEqual((found.services["tv"], found.shares["tv"], found.data["tv"]), ("tv", ["/volume2/tv"], "${HOPPERS}/media/tv/data"))
        self.assertEqual(found.spelled("${HOPPERS}/x"), "${HOPPERS:?set HOPPERS}/x")

    def test_code_in_a_folder_and_what_only_looks_like_one(self):
        self.assertEqual(hopper(one("HOPPER_PROCESS: ${CODE}/mine a"))["process"],
                         {"kind": "path", "location": "${CODE}/mine", "arguments": ["a"]})
        self.assertEqual(hopper(one("HOPPER_PROCESS: ${CODE:-https://a.b/x}/mine a"))["process"]["kind"], "git")

    def test_shared_blocks_and_lists(self):
        found = read(stack_text("made/awkward.yaml"))
        self.assertEqual(found.hoppers[0]["docker"], {"image": "${REGISTRY}hopper:${IMAGE_TAG}", "labels": {
            "yard.note": "spaces inside the braces", "other": "x"}})
        self.assertEqual((found.hoppers[1]["output"], found.hoppers[1]["environment"]), ("sorted", {"PRICE": "$5"}))

    def test_folders_nothing_uses(self):
        self.assertEqual(read(one() + "x-hopper-yard:\n  unattached_folders: ['${LAB}/later']\n").unattached_folders, ("${LAB}/later",))

    def test_what_isn_t_a_hopper_is_said(self):
        text = one() + "  db:\n    image: postgres\n  ui:\n    image: hopper-stack:latest\nnetworks: {back: {}}\nx-more: 1\n"
        self.assertEqual(said(text, "note"), ["db, networks: no part of a hopper, so not in the .stack"])

    def test_what_s_wrong_is_said_of_whom(self):
        for text, message in (
                (one("HOPPER_MAX_FILES: many"), "take: HOPPER_MAX_FILES must be a whole number, not 'many'"),
                (one("HOPPER_OUTPTU: x"), "take: HOPPER_OUTPTU isn't one of hopper's settings"),
                (one("HOPPER_GIT_TOKEN: abc"), "take: HOPPER_GIT_TOKEN is a secret: write a reference (${HOPPER_GIT_TOKEN}), never its value"),
                (one("HOPPER_PROCESS: filebot x"), "take: HOPPER_PROCESS: 'filebot' isn't hopper's own processor (move)"),
                (one("HOPPER_POSTPROCESS: 'cleanup \"a'"), "take: HOPPER_POSTPROCESS: "),
                (one("ODD: $${X}"), "take: ODD has a ${X} that isn't a variable, which a .stack would take for one"),
                (one("ODD: ${X:+y}"), "take: ODD: ${X:+y} is one thing when X has a value and another when it hasn't: a .stack can't say that"),
                (one("ODD: ${X:-${Y}/z}"), "take: ODD: X's default is written with another variable: a .stack can't say that"),
                (one("HOPPER_STALLED_MINUTES: ${M}"), "take: HOPPER_STALLED_MINUTES is a variable, in minutes, and a .stack counts seconds"),
                (one().replace("name: lab\n", ""), "the stack has no name (compose's top-level name:)"),
                (one().replace("HOPPER_NAME: take", "HOPPER_NAME: ''"), "service take: a hopper's name is required"),
                ("name: lab\nservices:\n  web:\n    image: nginx\n", "there's no hopper in it (a service with a HOPPER_NAME)")):
            with self.subTest(message):
                found = said(text, "error")
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(message), found[0])

    def test_what_s_wrong_stays_in_the_file(self):
        """Whatever a .stack can't hold is left as it is, whatever else is changed."""
        for more in ("HOPPER_MAX_FILES: many", "HOPPER_PROCESS: filebot x", "ODD: ${X:+y}", "HOPPER_STALLED_MINUTES: ${M}", "HOPPER_OUTPTU: x"):
            text = one(more)
            self.assertEqual(yaml.write(read(text), onto=text), text)
            _, after = changed(text, "take", unprocessed="odd")
            self.assertIn(more, after)


class TypedTests(unittest.TestCase):
    """A hopper's settings typed again, as a form has them: in compose's words."""

    def typed(self, **given):
        stack, wrong = yaml.typed(read(one()), "take", {f"HOPPER_{key.upper()}": text for key, text in given.items()})
        return stack, [problem.message for problem in wrong]

    def test_they_re_read_as_the_file_is(self):
        stack, wrong = self.typed(process='${PROCESSORS}/filebot.git@v1 TheMovieDB "{ny} $$5"', output="", input="${LAB:-/volume2/lab}/new")
        self.assertEqual(wrong, [])
        self.assertEqual(stack.hoppers[0], {"name": "take", "input": "${LAB}/new", "preprocess": {"max_files": 25}, "docker": hopper(one())["docker"], "process": {
            "kind": "git", "location": "${PROCESSORS}/filebot.git@v1", "arguments": ["TheMovieDB", "{ny} $5"]}})
        self.assertEqual(stack.variables, {"LAB": "/volume2/lab", "PROCESSORS": None})

    def test_what_s_wrong_with_them(self):
        self.assertIn("take: HOPPER_PROCESS: 'filebot' isn't hopper's own processor", self.typed(process="filebot x")[1][0])
        self.assertIn("LAB has two defaults here, /volume2/lab and /volume3/lab", self.typed(input="${LAB:-/volume3/lab}/new")[1][0])

    def test_the_rest_stays(self):
        """What's wrong with something else is no reason to refuse this, nor to write it anew."""
        text = one("HOPPER_PROCESS: filebot  x\n      HOPPER_PROCESS_TIMEOUT_MINUTES: 9")
        stack, wrong = yaml.typed(read(text), "take", {"HOPPER_OUTPUT": "library"})
        self.assertEqual(wrong, [])
        self.assertEqual(changed_lines(text, yaml.write(stack, onto=text)), (["      HOPPER_OUTPUT: sorted"], ["      HOPPER_OUTPUT: library"]))
        stack, _ = yaml.typed(read(text), "take", {"HOPPER_PROCESS": "all"})
        self.assertEqual(stack.hoppers[0]["process"], {"kind": "standard", "name": "all", "timeout_seconds": 540})
        self.assertEqual(yaml.typed(stack, "take", {"HOPPER_PROCESS": None})[0].hoppers[0]["process"], {"kind": "standard", "name": "move", "timeout_seconds": 540})


class MountTests(unittest.TestCase):
    """A hopper sees only what its service mounts, and that at its own path."""

    def problems(self, text, values=None):
        found = yaml.read(text)
        return [problem.message for problem in yaml.mount_problems(found, values or {})]

    def test_nothing_wrong(self):
        for name in ("nas/media.yaml", "hopper/compose.yaml", "made/chain.yaml", "made/awkward.yaml", "hop/family.yaml"):
            self.assertEqual(self.problems(stack_text(name)), [], name)
        self.assertEqual(self.problems(one()), [])
        self.assertEqual(self.problems(one(), {"LAB": "/volume3/lab"}), [])

    def test_what_is(self):
        mount = "${LAB:-/volume2/lab}:${LAB:-/volume2/lab}"
        self.assertEqual(self.problems(one().replace(f"      - {mount}\n", "")), ["take mounts no share"])
        self.assertEqual(self.problems(one("HOPPER_UNPROCESSED: /volume2/tv/x")), ["take's folder /volume2/tv/x is in no share it mounts"])
        self.assertEqual(self.problems(one().replace(mount, "/volume2/lab:/lab").replace("${LAB:-/volume2/lab}/_in", "/lab/_in")),
                         ["take mounts /volume2/lab at /lab: mount each share at its own path (/volume2/lab:/volume2/lab) and use "
                          "that path in its settings"])

    def test_the_three_it_renames_between_are_in_one_mount(self):
        text = one("HOPPER_UNPROCESSED: /volume2/lab/odd/x").replace("${LAB:-/volume2/lab}:${LAB:-/volume2/lab}",
                                                                     "/volume2/lab:/volume2/lab\n      - /volume2/lab/odd:/volume2/lab/odd")
        self.assertEqual(self.problems(text), ["take's output is in the mount /volume2/lab, and its unprocessed folder in /volume2/lab/odd: "
                                               "files are renamed from its workspace into its output or its unprocessed folder, and a rename "
                                               "stays inside one mount: mount the share once, whole"])


class OntoTests(unittest.TestCase):
    """Written into the file that's there."""

    def test_untouched_every_file_comes_back_byte_for_byte(self):
        for file in stack_files():
            with self.subTest(str(file.relative_to(STACKS))):
                text = file.read_text()
                self.assertEqual(yaml.write(read(text), onto=text), text)

    NEW = {"input": ("HOPPER_INPUT", "/volume9/changed/_in"), "output": ("HOPPER_OUTPUT", "/volume9/changed/out"),
           "unprocessed": ("HOPPER_UNPROCESSED", "/volume9/changed/aside"), "workspace": ("HOPPER_WORKSPACE", "/volume9/.hopper/changed"),
           "process": ("HOPPER_PROCESS", {"kind": "git", "location": "http://g/changed.git@v9", "arguments": ["--changed"]}),
           "postprocess": ("HOPPER_POSTPROCESS", [{"kind": "standard", "name": "notify", "arguments": ["changed"]}])}

    def test_one_thing_changed_is_one_value(self):
        for file in stack_files():
            text = file.read_text()
            for item in read(text).hoppers:
                for key, (variable, value) in self.NEW.items():
                    if key == "process":
                        value = {**{k: v for k, v in item.get("process", {}).items() if k == "max_attempts"}, **value}
                    with self.subTest(str(file.relative_to(STACKS)), hopper=item["name"], changed=key):
                        wanted, after = changed(text, item["name"], **{key: value})
                        removed, added = changed_lines(text, after)
                        about = [line for line in added if "volume9" not in line or variable in line]      # its share is mounted, too
                        self.assertEqual(len(about), 1, added)
                        self.assertIn(variable, about[0])
                        for line in [line for line in removed if variable not in line and not line.lstrip().startswith(("- ", "volumes:"))]:
                            self.assertGreater(indent(line), indent(removed[0]))        # the rest of a block's lines
                        self.assertEqual(read(after).hoppers, wanted.hoppers)

    def test_taken_out_its_line_goes(self):
        _, after = changed(stack_text("nas/media.yaml"), "books", unprocessed=None)
        self.assertEqual(changed_lines(stack_text("nas/media.yaml"), after), (["      HOPPER_UNPROCESSED: _unsorted"], []))
        with self.assertRaises(ComposeError):
            changed(stack_text("made/awkward.yaml"), "movies", output=None)             # it's from a shared block

    def test_a_setting_changed(self):
        text = one("HOPPER_MAX_FILES: \"25\"  # slow\n      HOPPER_STALLED_MINUTES: 45")
        _, after = changed(text, "take", preprocess={"max_files": 30, "stalled_seconds": 2700})
        self.assertEqual(changed_lines(text, after), (['      HOPPER_MAX_FILES: "25"  # slow'], ["      HOPPER_MAX_FILES: '30'  # slow"]))

    def test_a_variable_keeps_the_words_the_file_has_for_it(self):
        _, after = changed(one(), "take", unprocessed="${LAB}/odd", environment={"KEY": "${KEY}", "COST": "$5"})
        self.assertIn("      HOPPER_UNPROCESSED: ${LAB:-/volume2/lab}/odd\n", after)
        self.assertIn("      KEY: ${KEY:?}\n", after)
        self.assertIn("      COST: $$5\n", after)

    def test_another_default_is_written_wherever_the_variable_is(self):
        wanted = replace(read(one()), variables={"LAB": "/volume3/lab"})
        after = yaml.write(wanted, onto=one())
        self.assertNotIn("/volume2/lab", after)
        self.assertEqual(read(after), wanted)

    def test_a_share_follows_its_folders(self):
        """The one it no longer needs is replaced where it was; one mounted for something else stays."""
        text = one() + "      - /volume1/keys:/keys:ro\n"
        after = changed(text, "take", input="/volume2/movies/_in")[1]
        self.assertIn("- ${LAB:-/volume2/lab}:${LAB:-/volume2/lab}\n", changed(one(), "take", input="${LAB}/new/in")[1])
        self.assertNotIn("/volume2/lab", after)
        self.assertEqual(ComposeFile(after).volumes("take")[1:], [("/volume2/movies", "/volume2/movies"), (
            "/volume1/docker/hopper/lab/take/data", "/data"), ("/volume1/keys", "/keys")])
        both = changed(one("HOPPER_UNPROCESSED: ${LAB}/odd"), "take", input="/volume2/movies/_in")[1]
        self.assertIn("- /volume2/movies:/volume2/movies\n", both)
        self.assertIn("- ${LAB:-/volume2/lab}:${LAB:-/volume2/lab}\n", both)

    def test_a_share_is_in_the_words_its_folders_are_in(self):
        """/volume2/lab is the same place as ${LAB:-/volume2/lab}, until LAB is something else."""
        plain = one().replace("${LAB:-/volume2/lab}", "/volume2/lab")
        there = replace(read(plain), variables={"LAB": "/volume2/lab"})
        text = yaml.write(replace(there, hoppers=({**there.hoppers[0], "input": "${LAB}/_in"},)), onto=plain)
        self.assertEqual(changed_lines(plain, text)[1], ["      HOPPER_INPUT: ${LAB:-/volume2/lab}/_in", "      - ${LAB:-/volume2/lab}:${LAB:-/volume2/lab}"])

    def test_what_a_stack_leaves_out_of_docker_stays_and_what_it_says_is_set(self):
        text = one() + "    mem_limit: 512m\n"
        self.assertEqual(changed(text, "take", docker=None)[1], text)
        _, after = changed(text, "take", docker={"image": "hopper:2", "mem_limit": "1g", "labels": {"a": "b"}})
        self.assertEqual(ComposeFile(after).service("take")["labels"], {"a": "b"})
        self.assertIn("image: hopper:2\n", after)
        self.assertIn("mem_limit: 1g\n", after)

    def test_a_hopper_gone_and_a_hopper_more(self):
        text = stack_text("nas/media.yaml")
        was = read(text)
        after = yaml.write(replace(was, hoppers=tuple(item for item in was.hoppers if item["name"] != "music")), onto=text)
        removed, added = changed_lines(text, after)
        self.assertEqual((removed[0], added), ("  music:", []))
        self.assertTrue(all("tv" not in line and "web" not in line for line in removed))
        again = yaml.write(was, onto=after)
        self.assertEqual({item["name"]: item for item in read(again).hoppers}, {item["name"]: item for item in was.hoppers})

    def test_the_stack_s_name_and_its_loose_folders(self):
        text = stack_text("nas/books.yaml")
        self.assertEqual(yaml.write(replace(read(text), name="media"), onto=text), "name: media\n" + text)
        loose = yaml.write(replace(read(one()), unattached_folders=("${LAB}/later",)), onto=one())
        self.assertEqual(read(loose).unattached_folders, ("${LAB}/later",))
        self.assertTrue(loose.startswith(one()))
        self.assertEqual(yaml.write(read(one()), onto=loose), one())


class NewTests(unittest.TestCase):
    """A new file."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for name in ("stack.env", "test.env"):
            shutil.copy(STACKS / "hopper" / "test.env", self.folder / name)
        with (self.folder / "test.env").open("a") as file:
            file.writelines(f"{name}={value}\n" for name, value in VALUES.items())

    def test_made_from_what_was_read_it_s_the_same_stack(self):
        for file in stack_files():
            found = yaml.read(file.read_text())
            if any(mistake.level == "error" for mistake in found.said):
                continue
            with self.subTest(str(file.relative_to(STACKS))):
                again = yaml.read(yaml.write(found.design))
                self.assertEqual([mistake for mistake in again.said if mistake.level != "note"], [])
                resolved = [design.resolve(one, VALUES) for one in (found.design, again.design)]
                self.assertEqual([replace(hopper, docker={}) for hopper in sorted(resolved[0].hoppers, key=lambda h: h.name)],
                                 [replace(hopper, docker={}) for hopper in sorted(resolved[1].hoppers, key=lambda h: h.name)])
                self.assertIsNone(compose_problem(yaml.write(found.design), self.folder))

    def test_two_lines_are_enough(self):
        text = yaml.write(design.read('{"format": 1, "stack": "s", "hoppers": [{"name": "a", "input": "/srv/x/in"}]}'))
        compose = ComposeFile(text)
        self.assertEqual(compose.environment("a"), {"HOPPER_NAME": "a", "HOPPER_INPUT": "/srv/x/in"})
        self.assertEqual(compose.volumes("a"), [("/var/run/docker.sock", "/var/run/docker.sock"),
                                                ("/volume1/docker/hopper/s/a/data", "/data"), ("/srv/x", "/srv/x")])
        self.assertEqual(compose.service_names(), ["a"])

    def test_the_web_ui_is_there_when_it_s_asked_for(self):
        made = design.read('{"format": 1, "stack": "s", "hoppers": [{"name": "a", "input": "/srv/x/in", '
                           '"docker": {"image": "reg/hopper:0.12.1", "env_file": "prod.env"}}]}')
        web = ComposeFile(yaml.write(made, web_ui=True)).service("web-ui")
        self.assertEqual((web["image"], web["env_file"]), ("reg/hopper-stack:latest", "prod.env"))    # from that registry, its own tag
        onto = yaml.write(made, web_ui=True, onto=yaml.write(made))
        self.assertEqual(ComposeFile(onto).service_names(), ["a", "web-ui"])
        self.assertEqual(yaml.write(made, web_ui=True, onto=onto), onto)

    def test_what_it_mounts(self):
        def mounts(**fields):
            made = Design("s", ({"name": "a", **fields},), {"M": "/volume2/movies", "T": "/volume2/tv/in", "X": None})
            return [source for source, target in ComposeFile(yaml.write(made)).volumes("a")[2:]]
        self.assertEqual(mounts(input="${M}/in"), ["${M:-/volume2/movies}"])
        self.assertEqual(mounts(input="${M}/in", output="/volume2/movies/out"), ["${M:-/volume2/movies}"])
        self.assertEqual(mounts(input="/volume2/movies/a/b/in", output="/volume2/tv/out", unprocessed="/volume2/tv/odd", workspace="/volume2/tv/w"),
                         ["/volume2/movies", "/volume2/tv"])
        self.assertEqual(mounts(input="${X}/in"), ["${X:?}"])
        self.assertEqual(mounts(input="/srv/one/in", output="/srv/two/out"), ["/srv"])
        self.assertEqual(mounts(input="${T}", output="sorted"), ["/volume2/tv"])            # the whole path is a variable
        self.assertEqual(mounts(input="${X}", output="sorted"), ["${X:?}"])
        self.assertEqual(mounts(input="${T}/x", output="/volume2/tv/out"), ["/volume2/tv"])
        self.assertEqual(mounts(input="/volume2/x/in", process={"kind": "path", "location": "/volume1/dev/mine"},
                                postprocess=[{"kind": "path", "location": "/volume2/x/_steps/tidy"}]), ["/volume2/x", "/volume1/dev/mine"])


VALUES = {"PROCESSORS": "http://g/p", "POSTPROCESSORS": "http://g/q", "INBOX": "/volume2/inbox", "MOVIES": "/volume2/movies", "HOPPERS": "/v",
          "PUID": "1", "PGID": "1", "GOTIFY_TOKEN": "x", "FILEBOT_LICENSE": "x"}

if __name__ == "__main__":
    unittest.main()
