"""blueprint: the names hop goes by, hopper's and those around it."""
import unittest

from hop import blueprint


class NamesTests(unittest.TestCase):
    def test_a_processor_from_an_organization(self):
        for address, found in (("${PROCESSORS}/filebot.git", ("PROCESSORS", "filebot")), ("${POSTPROCESSORS}/print", ("POSTPROCESSORS", "print")),
                               ("http://g/hopper-processor/filebot.git", None), ("${PROCESSORS}/a/b.git", None), (None, None)):
            with self.subTest(address):
                self.assertEqual(blueprint.organization_of(address), found)

    def test_a_word_is_quoted_when_it_has_to_be(self):
        for word, quoted in (("*.nfo", "*.nfo"), ("{ny} {vf}", "'{ny} {vf}'"), ("", '""'), ("a;b", "'a;b'")):
            with self.subTest(word):
                self.assertEqual(blueprint.quote(word), quoted)

    def test_a_secret_is_no_setting(self):
        self.assertTrue(blueprint.is_secret("HOPPER_GIT_TOKEN"))
        self.assertFalse(blueprint.is_secret("HOPPER_STAGING"))


if __name__ == "__main__":
    unittest.main()
