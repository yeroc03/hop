"""variables: ${NAMES} in a compose file, as compose reads them."""
import unittest

from helpers import stack_text

from hop.variables import Unset, fill, names, refer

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


class NamesTests(unittest.TestCase):
    def test_every_variable_in_a_text(self):
        self.assertIn("GOTIFY_TOKEN", names(stack_text("hopper/compose.yaml")))
        self.assertEqual(names("${A}/$B ${C:-${D}} $$E $${F} ${G:?no $H}"), {"A", "B", "C", "D", "G", "H"})


if __name__ == "__main__":
    unittest.main()
