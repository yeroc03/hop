"""compose: a compose file read and changed through yaml-edit."""
import unittest

from helpers import changed_lines, stack_text
from hopper_yard.compose import (ComposeError, ComposeFile, image_name, project_name_problem,
                                 split_outside_variables, split_variable)

MAP_FORM = """\
services:
  movies:
    environment:
      HOPPER_NAME: movies      # a comment
      HOPPER_MAX_FILES: 25
      HOPPER_ENABLED: true
      EMPTY:
"""


class EnvironmentTests(unittest.TestCase):

    def test_map_form_values_are_text(self):
        environment = ComposeFile(MAP_FORM).environment("movies")
        self.assertEqual(environment, {"HOPPER_NAME": "movies", "HOPPER_MAX_FILES": "25",
                                       "HOPPER_ENABLED": "true", "EMPTY": None})

    def test_list_form(self):
        environment = ComposeFile(stack_text("made/awkward.yaml")).environment("filter")
        self.assertEqual(environment["HOPPER_INPUT"], "${MOVIES}/_download")
        self.assertEqual(environment["HOPPER_POSTPROCESS"], 'cleanup "*.nfo"; delete')

    def test_merged_values_are_read_through(self):
        environment = ComposeFile(stack_text("made/awkward.yaml")).environment("movies")
        self.assertEqual(environment["HOPPER_OUTPUT"], "sorted")            # from <<: *common
        self.assertEqual(environment["HOPPER_UNPROCESSED"], "${MOVIES}/_unsorted")  # its own wins

    def test_setting_a_value_changes_only_its_line(self):
        compose = ComposeFile(MAP_FORM)
        compose.set_variable("movies", "HOPPER_NAME", "films")
        self.assertEqual(changed_lines(MAP_FORM, compose.text()),
                         (["      HOPPER_NAME: movies      # a comment"],
                          ["      HOPPER_NAME: films      # a comment"]))

    def test_list_form_stays_a_list(self):
        text = stack_text("made/awkward.yaml")
        compose = ComposeFile(text)
        compose.set_variable("filter", "HOPPER_OUTPUT", "/volume2/movies/out")
        compose.set_variable("filter", "HOPPER_PROCESS", "copy")
        compose.set_variable("filter", "HOPPER_POSTPROCESS", None)
        removed, added = changed_lines(text, compose.text())
        self.assertEqual(removed, ["      - HOPPER_OUTPUT=.hopperyard/awkward/pass/filter",
                                   '      - HOPPER_POSTPROCESS=cleanup "*.nfo"; delete'])
        self.assertEqual(added, ["      - HOPPER_OUTPUT=/volume2/movies/out",
                                 "      - HOPPER_PROCESS=copy"])

    def test_an_inherited_value_is_overridden_in_the_service(self):
        text = stack_text("made/awkward.yaml")
        compose = ComposeFile(text)
        compose.set_variable("movies", "HOPPER_OUTPUT", "library")
        self.assertEqual(changed_lines(text, compose.text()), ([], ["      HOPPER_OUTPUT: library"]))
        self.assertEqual(compose.environment("movies")["HOPPER_OUTPUT"], "library")

    def test_an_inherited_value_cant_be_removed_here(self):
        compose = ComposeFile(stack_text("made/awkward.yaml"))
        with self.assertRaises(ComposeError):
            compose.set_variable("movies", "HOPPER_OUTPUT", None)

    def test_a_shared_environment_isnt_replaced(self):
        text = "x: &e\n  environment:\n    A: 1\nservices:\n  s:\n    <<: *e\n"
        with self.assertRaises(ComposeError):
            ComposeFile(text).set_variable("s", "B", "2")

    def test_a_service_without_an_environment_gets_one(self):
        compose = ComposeFile("services:\n  s:\n    image: x\n")
        compose.set_variable("s", "HOPPER_NAME", "s")
        self.assertEqual(compose.environment("s"), {"HOPPER_NAME": "s"})

    def test_awkward_values_are_quoted_as_yaml_needs(self):
        for value in ("*.nfo *.txt", "a # b", "a: b", "-x", "true", "25", "two\nlines", "'q'"):
            compose = ComposeFile(MAP_FORM)
            compose.set_variable("movies", "X", value)
            self.assertEqual(ComposeFile(compose.text()).environment("movies")["X"], value)


class VolumeTests(unittest.TestCase):

    def test_short_long_and_flow_forms(self):
        self.assertEqual(ComposeFile(stack_text("nas/books.yaml")).volumes("books"),
                         [("/var/run/docker.sock", "/var/run/docker.sock"),
                          ("/volume1/docker/hopper/media/books/data", "/data"),
                          ("/volume2/books", "/volume2/books")])
        self.assertEqual(ComposeFile(stack_text("made/awkward.yaml")).volumes("filter"),
                         [("${MOVIES}", "${MOVIES}")])
        self.assertEqual(ComposeFile(stack_text("made/fanout.yaml")).volumes("split")[1],
                         ("/volume2/books", "/volume2/books"))

    def test_colons_inside_variables_dont_split(self):
        self.assertEqual(split_outside_variables("${X:-/a}:/b:ro", ":"), ["${X:-/a}", "/b", "ro"])

    def test_adding_a_volume_follows_the_lists_layout(self):
        text = stack_text("nas/books.yaml")
        compose = ComposeFile(text)
        compose.add_volume("books", "/volume2/tv:/volume2/tv")
        self.assertEqual(changed_lines(text, compose.text()), ([], ["      - /volume2/tv:/volume2/tv"]))


class NameAndServiceTests(unittest.TestCase):

    def test_a_missing_name_goes_first(self):
        text = stack_text("nas/books.yaml")
        compose = ComposeFile(text)
        self.assertIsNone(compose.name())
        compose.set_name("media")
        self.assertEqual(compose.text(), "name: media\n" + text)

    def test_an_existing_name_is_replaced(self):
        compose = ComposeFile(stack_text("nas/media.yaml"))
        compose.set_name("films")
        self.assertTrue(compose.text().startswith("name: films\n\nservices:\n"))

    def test_services_are_added_and_removed(self):
        compose = ComposeFile(stack_text("nas/media.yaml"))
        compose.add_service("filter", "filter:\n  image: hopper:latest\n  volumes:\n    - /a:/a\n")
        compose.remove_service("tv")
        self.assertEqual(compose.service_names(), ["books", "movies", "music", "web-ui", "filter"])
        self.assertIn("\n  filter:\n    image: hopper:latest\n    volumes:\n      - /a:/a\n",
                      compose.text())
        with self.assertRaises(ComposeError):
            compose.add_service("books", "books:\n  image: x\n")

    def test_a_service_into_empty_services(self):
        compose = ComposeFile("name: x\nservices:\n")
        compose.add_service("a", "a:\n  image: y\n")
        self.assertEqual(compose.text(), "name: x\nservices:\n  a:\n    image: y\n")

    def test_not_yaml(self):
        with self.assertRaises(ComposeError):
            ComposeFile("services: [\n")


class SmallHelperTests(unittest.TestCase):

    def test_image_names(self):
        self.assertEqual(image_name("${REGISTRY:-}hopper-web:${IMAGE_TAG:-latest}"), "hopper-web")
        self.assertEqual(image_name("gitea.home.lan:3000/doug/hopper:0.7"), "hopper")
        self.assertEqual(image_name("hopper-web:latest"), "hopper-web")
        self.assertEqual(image_name(""), "")

    def test_list_form_items(self):
        self.assertEqual(split_variable("A=b=c"), ("A", "b=c"))
        self.assertEqual(split_variable("A="), ("A", ""))
        self.assertEqual(split_variable("A"), ("A", None))

    def test_stack_names(self):
        self.assertIsNone(project_name_problem("media"))
        for bad in (None, "", "Media", "-x", "a b"):
            self.assertIsNotNone(project_name_problem(bad), bad)


if __name__ == "__main__":
    unittest.main()
