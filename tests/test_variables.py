"""variables: ${NAMES} in a compose file, as compose reads them."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import stack_text

from hop.variables import Unset, fill, fill_known, names, read_env, refer

VALUES = {"A": "one", "EMPTY": "", "TOKEN": "hush"}


class FillTests(unittest.TestCase):
    def test_as_compose_fills_them(self):
        for text, expected in (
                ("${A}/x", "one/x"), ("$A/x", "one/x"), ("${A}${A}", "oneone"),
                ("${NONE:-/volume2/tv}/_in", "/volume2/tv/_in"), ("${EMPTY:-d}", "d"), ("${EMPTY-d}", ""),
                ("${A:-d}", "one"), ("${A:?say so}", "one"), ("${A:+yes}", "yes"), ("${NONE:+yes}", ""),
                ("${NONE:-${A}}", "one"), ("${NONE:-${NONE2:-deep}}/x", "deep/x"),
                ("costs $$5", "costs $5"), ("$${A}", "${A}"), ("a $ b", "a $ b"), ("", ""),
                ("{ny} {vf}", "{ny} {vf}")):
            with self.subTest(text):
                self.assertEqual(fill(text, VALUES), expected)

    def test_one_with_no_value_and_no_default_is_said_by_name(self):
        for text, name in (("${NONE}/x", "NONE"), ("$NONE", "NONE"), ("${NONE:?set it}", "NONE"),
                           ("${EMPTY:?set it}", "EMPTY"), ("${NONE:-${NONE2}}", "NONE2")):
            with self.subTest(text), self.assertRaises(Unset) as caught:
                fill(text, VALUES)
            self.assertEqual(caught.exception.name, name)


class FillKnownTests(unittest.TestCase):
    def test_one_with_no_value_stays_as_written(self):
        for text, filled in (("${A}/${NONE}/x", "/a/${NONE}/x"), ("${NONE:?set me}/$A", "${NONE:?set me}//a"),
                             ("${NONE:-${A}}", "/a"), ("$$A", "$A"), ("plain", "plain")):
            with self.subTest(text):
                self.assertEqual(fill_known(text, {"A": "/a"}), filled)


class ReferTests(unittest.TestCase):
    """The same, but a variable with a value is only named: what fills it in may be a secret."""

    def test_a_value_never_shows(self):
        for text, expected in (
                ("${TOKEN}", "${TOKEN}"), ("$TOKEN", "${TOKEN}"), ("${TOKEN:?set it}", "${TOKEN}"),
                ("${TOKEN:-none}", "${TOKEN}"), ("gotify://host/${TOKEN}?p=1", "gotify://host/${TOKEN}?p=1"),
                ("${NONE:-default}", "default"), ("${NONE:-}", ""), ("${NONE}", "${NONE}"),
                ("${NONE:?set it}", "${NONE}"), ("${NONE:-x${TOKEN}}", "x${TOKEN}"), ("plain $$5", "plain $5")):
            with self.subTest(text):
                self.assertEqual(refer(text, VALUES), expected)
                self.assertNotIn("hush", refer(text, VALUES))


ENV_FILE = r"""# what compose makes of each kind of line, as compose says it (below)
PLAIN=abc
SPACED = abc
COMMENT=1026   # my user
HASH=a#b
DOUBLE="a b" # c
SINGLE='a $b #c' # c
ROOT=/volume2
REFERS=${ROOT}/movies
BARE=$ROOT/movies
IN_DOUBLE="${ROOT}/movies"
IN_SINGLE='${ROOT}/movies'
DEFAULT=${NOPE:-x}/y
MISSING=${NOPE}/y
DOLLARS=a$$b
IN_DOUBLE_DOLLARS="a$$b"
ESCAPED="a\"b\\c\$d"
LINES="a\nb"
OVER="one
two=2"
export EXPORTED=1
EMPTY=
LATER=${AFTER}
AFTER=z
NOT_ONE
BACKSLASH=abc\t
AT_THE_END=pa$
NUMBER=pa$5x
EQUALS=x=y=z
"""


class EnvFileTests(unittest.TestCase):
    def test_each_kind_of_line(self):
        self.assertEqual(read_env(ENV_FILE), {
            "PLAIN": "abc", "SPACED": "abc", "COMMENT": "1026", "HASH": "a#b", "DOUBLE": "a b",
            "SINGLE": "a $b #c", "ROOT": "/volume2", "REFERS": "/volume2/movies", "BARE": "/volume2/movies",
            "IN_DOUBLE": "/volume2/movies", "IN_SINGLE": "${ROOT}/movies", "DEFAULT": "x/y", "MISSING": "/y",
            "DOLLARS": "a$b", "IN_DOUBLE_DOLLARS": "a$b", "ESCAPED": 'a"b\\c$d', "LINES": "a\nb",
            "OVER": "one\ntwo=2", "EXPORTED": "1", "EMPTY": "", "LATER": "", "AFTER": "z", "BACKSLASH": "abc\\t",
            "AT_THE_END": "pa$", "NUMBER": "pa$5x", "EQUALS": "x=y=z"})

    def test_compose_says_the_same(self):
        if shutil.which("docker") is None:
            self.skipTest("docker compose isn't installed")
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "a.env").write_text(ENV_FILE)
        (folder / "compose.yaml").write_text("name: x\nservices:\n  a:\n    image: b\n    env_file: a.env\n")
        said = subprocess.run(["docker", "compose", "-f", str(folder / "compose.yaml"), "config", "--format", "json"],
                              capture_output=True, text=True)
        if said.returncode:
            self.skipTest(said.stderr)
        found = json.loads(said.stdout)["services"]["a"]["environment"]
        self.assertEqual({name: value.replace("$$", "$") for name, value in found.items()}, read_env(ENV_FILE))

    def test_what_came_before_fills_it_in_too(self):
        self.assertEqual(read_env("B=${A}/b", {"A": "/a"}), {"B": "/a/b"})


class NamesTests(unittest.TestCase):
    def test_every_variable_in_a_text(self):
        self.assertIn("GOTIFY_TOKEN", names(stack_text("hopper/compose.yaml")))
        self.assertEqual(names("${A}/$B ${C:-${D}} $$E $${F} ${G:?no $H}"), {"A", "B", "C", "D", "G", "H"})


if __name__ == "__main__":
    unittest.main()
