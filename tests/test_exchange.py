"""exchange: a compose file as the stack's JSON (hopper's docs/stack.md), and back."""
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from helpers import STACKS, compose_problem, stack_text

from hop import checks
from hop.compose import ComposeFile
from hop.exchange import Env, ExchangeError, from_compose, to_compose
from hop.translate import read_stack
from hopper.spec import stack as spec

READABLE = ("hop/*.yaml", "hopper/compose.yaml", "nas/media.yaml", "made/chain.yaml", "made/fanin.yaml",
            "made/fanout.yaml")


ENV = Env(instead={**Env.of_file(STACKS / "hopper" / "test.env").instead, "INBOX": "/volume2/inbox"})


def stacks():
    """Every test stack a hopper would run: (its name here, its text, what fills it in)."""
    for pattern in READABLE:
        for path in sorted(STACKS.glob(pattern)):
            yield str(path.relative_to(STACKS)), path.read_text(), ENV


def exchanged(text, env=Env()):
    found, notes = from_compose(ComposeFile(text), env)
    return json.loads(spec.write(found)), notes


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


def one(more="HOPPER_MAX_FILES: 25", image="hopper:1", env=Env()):
    content, notes = exchanged(ONE.format(more=more, image=image), env)
    return content["hoppers"][0], notes


class FromComposeTests(unittest.TestCase):
    def test_a_hopper_is_all_there(self):
        hopper, notes = one()
        self.assertEqual((hopper["input"], hopper["output"], hopper["unprocessed"]),
                         ("/volume2/lab/_in", "/volume2/lab/sorted", "/volume2/lab/_unprocessed"))
        self.assertEqual(hopper["preprocess"]["max_files"], 25)
        self.assertEqual(hopper["process"]["name"], "move")
        self.assertEqual(hopper["docker"], {"image": "hopper:1", "data": "/volume1/docker/hopper",
                                            "env_file": "stack.env"})
        self.assertEqual(notes, [])

    def test_the_env_file_fills_in_its_own_settings_and_paths(self):
        env = Env({"stack.env": {"LAB": "/volume3/lab", "HOPPER_SCAN_SECONDS": "5", "HOPPER_MAX_FILES": "1"}})
        hopper, _ = one(env=env)
        self.assertEqual(hopper["input"], "/volume3/lab/_in")
        self.assertEqual(hopper["preprocess"]["scan_seconds"], 5)
        self.assertEqual(hopper["preprocess"]["max_files"], 25)             # the service's own wins

    def test_what_hopper_reads_from_the_env_file_is_there_and_the_rest_is_said(self):
        env = Env({"stack.env": {"LAB": "/volume3/lab", "PUID": "1026", "TZ": "Europe/Rome", "LICENSE": "hush",
                                 "HOPPER_GIT_TOKEN": "hush", "APPRISE_URLS": "gotify://h/hush"}})
        hopper, notes = one(env=env)
        self.assertEqual(hopper["environment"], {"PUID": "1026", "TZ": "Europe/Rome",
                                                 "APPRISE_URLS": "${APPRISE_URLS}",
                                                 "HOPPER_GIT_TOKEN": "${HOPPER_GIT_TOKEN}"})
        self.assertEqual(notes, ["stack.env gives the hoppers LICENSE too, which isn't in the JSON: it says to "
                                 "read that file (docker.env_file)"])                               # not LAB

    def test_a_variable_named_in_the_file_stays_a_name(self):
        env = Env({".env": {"KEY": "hush"}})
        for more, said in (("LICENSE: ${KEY:?set it}", {"LICENSE": "${KEY}"}),
                           ("URL: gotify://host/${KEY}", {"URL": "gotify://host/${KEY}"}),
                           ("URL: ${NONE:-http://here}", {"URL": "http://here"}),
                           ("URL: ${NONE:-}", {}), ("FIXED: plain", {"FIXED": "plain"}),
                           ("COST: $$5", {"COST": "$5"}), ("KEY:", {"KEY": "${KEY}"}),
                           ("HOPPER_GIT_TOKEN: ${KEY}", {"HOPPER_GIT_TOKEN": "${KEY}"})):
            with self.subTest(more):
                hopper, _ = one(more, env=env)
                self.assertEqual(hopper["environment"], said)
                self.assertNotIn("hush", json.dumps(hopper))

    def test_no_secret_leaves_any_test_stack(self):
        text = stack_text("hopper/compose.yaml")
        env = Env({".env": {**dict.fromkeys(("GOTIFY_TOKEN", "FILEBOT_LICENSE", "GIT_TOKEN",
                                                  "JELLYFIN_TOKEN"), "hush"), "HOPPERS": "/v", "PUID": "1",
                                 "PGID": "1", "PROCESSORS": "https://a.b/p", "POSTPROCESSORS": "https://a.b/q"}})
        content, notes = exchanged(text, env)
        self.assertNotIn("hush", json.dumps([content, notes]))
        self.assertEqual(content["hoppers"][1]["environment"]["APPRISE_URLS"],
                         "gotify://gotify.home.lan/${GOTIFY_TOKEN}")

    def test_what_s_wrong_is_said_of_whom(self):
        for text, said in (
                (ONE.format(more="HOPPER_UNPROCESSED: ${AWAY}", image="x"),
                 "take: HOPPER_UNPROCESSED needs AWAY, and no env file gives it a value"),
                (ONE.format(more="HOPPER_MAX_FILES: many", image="x"),
                 "take: HOPPER_MAX_FILES must be a whole number, not 'many'"),
                (ONE.format(more="HOPPER_OUTPTU: x", image="x"), "take: HOPPER_OUTPTU isn't one of hopper's settings"),
                (ONE.format(more="HOPPER_GIT_TOKEN: abc", image="x"),
                 "take: HOPPER_GIT_TOKEN is a secret: write a reference (${HOPPER_GIT_TOKEN}), never its value"),
                (ONE.format(more="ODD: $${X}", image="x"), "take: ODD has a ${ of its own"),
                (ONE.format(more="A: b", image="x").replace("name: lab\n", ""), "the stack has no name"),
                ("name: lab\nservices:\n  web:\n    image: nginx\n", "there's no hopper in it")):
            with self.subTest(said), self.assertRaises(ExchangeError) as caught:
                exchanged(text)
            self.assertIn(said, str(caught.exception))

    def test_a_mount_json_has_no_place_for_is_said(self):
        text = ONE.format(more="A: b", image="x") + "      - /volume1/keys:/keys:ro\n"
        _, notes = exchanged(text)
        self.assertEqual(notes, ["take: /volume1/keys mounted at /keys isn't in the JSON"])
        _, notes = exchanged(ONE.format(more="A: b", image="x").replace("lab/take/data", "mine"))
        self.assertEqual(len(notes), 1)
        self.assertIn("take: its data folder, /volume1/docker/hopper/mine, isn't in the JSON", notes[0])


class ToComposeTests(unittest.TestCase):
    def test_there_and_back_is_the_same_stack(self):
        """JSON to compose to JSON, for every stack here: the same text."""
        for name, text, env in stacks():
            with self.subTest(name):
                first, _ = from_compose(ComposeFile(text), env)
                written = to_compose(first)
                again, notes = from_compose(ComposeFile(written), env)
                self.assertEqual(self.as_said(again, first), self.as_said(first, first))
                self.assertEqual([note for note in notes if "too, which" not in note], [])

    def as_said(self, found, first):
        """The JSON, without what the first left to whoever starts it: an image, a data folder,
        an env file and what's read from there."""
        said = first.hoppers[0].docker
        return spec.write(replace(found, hoppers=tuple(replace(
            hopper, docker={key: value for key, value in hopper.docker.items() if key in said},
            settings={name: value for name, value in hopper.settings.items()
                      if "env_file" in said or name not in ("PUID", "PGID", "TZ")})
            for hopper in found.hoppers)))

    def test_what_it_writes_has_no_problems(self):
        for name, text, env in stacks():
            with self.subTest(name):
                before = [p.message for p in checks.check_stack(read_stack(to_compose(from_compose(
                    ComposeFile(text), env)[0])))]
                self.assertEqual(before, [])

    def test_docker_compose_takes_it(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        for name in ("stack.env", "test.env"):
            (self.folder / name).write_text((STACKS / "hopper" / "test.env").read_text())
        for name, text, env in stacks():
            with self.subTest(name):
                written = to_compose(from_compose(ComposeFile(text), env)[0])
                self.assertIsNone(compose_problem(written, self.folder))

    def test_by_hand_two_lines_are_enough(self):
        text = to_compose(spec.read('{"format": 1, "stack": "s", "hoppers": [{"name": "a", "input": "/srv/x/in"}]}'))
        compose = ComposeFile(text)
        self.assertEqual(compose.environment("a"),
                         {"HOPPER_NAME": "a", "HOPPER_INPUT": "/srv/x/in", "HOPPER_OUTPUT": "/srv/x/processed",
                          "HOPPER_UNPROCESSED": "/srv/x/_unprocessed", "HOPPER_PROCESS": "move"})
        self.assertIn(("/srv/x", "/srv/x"), compose.volumes("a"))

    def test_a_dollar_is_compose_s_only_where_it_names_a_variable(self):
        found = spec.read(json.dumps({"format": 1, "stack": "s", "hoppers": [{
            "name": "a", "input": "/volume2/x/in", "environment": {"COST": "$5", "URL": "http://h/${KEY}"},
            "process": {"kind": "standard", "name": "move", "arguments": ["a$b", "{name}"]}}]}))
        environment = ComposeFile(to_compose(found)).environment("a")
        self.assertEqual((environment["COST"], environment["URL"]), ("$$5", "http://h/${KEY:?set KEY}"))
        self.assertEqual(environment["HOPPER_PROCESS"], "move a$$b {name}")

    def test_what_hopper_reads_from_the_env_file_itself_isn_t_written_again(self):
        found = spec.read(json.dumps({"format": 1, "stack": "s", "hoppers": [{
            "name": "a", "input": "/volume2/x/in", "environment": {"APPRISE_URLS": "${APPRISE_URLS}", "PUID": "1026"},
            "docker": {"env_file": "prod.env", "image": "reg/hopper:0.12.1"}}]}))
        compose = ComposeFile(to_compose(found))
        self.assertNotIn("APPRISE_URLS", compose.environment("a"))
        self.assertEqual(compose.environment("a")["PUID"], "1026")
        self.assertEqual(compose.service("web-ui")["image"], "reg/hopper-web:0.12.1")    # one tag for both
        self.assertEqual(compose.service("web-ui")["env_file"], "prod.env")

    def test_code_in_a_folder_is_mounted_where_it_is(self):
        found = spec.read(json.dumps({"format": 1, "stack": "s", "hoppers": [{
            "name": "a", "input": "/volume2/x/in", "process": {"kind": "path", "location": "/volume1/dev/mine"},
            "postprocess": [{"kind": "path", "location": "/volume2/x/_steps/tidy"}]}]}))
        self.assertEqual(ComposeFile(to_compose(found)).volumes("a")[2:],
                         [("/volume2/x", "/volume2/x"), ("/volume1/dev/mine", "/volume1/dev/mine")])


if __name__ == "__main__":
    unittest.main()
