"""A compose file, opened through yaml-edit: read its services, change values in
place, and give back its text with everything else exactly as it was.

yaml-edit keeps the file as a syntax tree that remembers every byte, so a
value set here changes only that value's text: comments, quoting, blank lines
and the order of keys stay as they were written.

This module knows YAML and compose (the stack's name, its services, a
service's environment in either of compose's two forms, its volumes and
image) and nothing about hoppers.
"""
from __future__ import annotations

import re
from functools import wraps

from yaml_edit import Document

# compose's rule for a project's name (the stack's name).
PROJECT_NAME_RULE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def project_name_problem(name: str | None) -> str | None:
    """What's wrong with a stack's name, or None if compose accepts it."""
    if not name:
        return "the stack has no name (compose's top-level name:)"
    if not PROJECT_NAME_RULE.match(name):
        return (f"the stack's name {name!r} must be lower-case letters, digits, - or _, "
                "starting with a letter or digit")
    return None


class ComposeError(Exception):
    """The file can't be read, or changed as asked. The message says why."""


def changes(method):
    """A method that changes the file: what was read of it before is forgotten."""
    @wraps(method)
    def changing(self, *given):
        try:
            return method(self, *given)
        finally:
            self._content = None
    return changing


class ComposeFile:
    """One compose file."""

    def __init__(self, text: str):
        try:
            self.document = Document.parse(text)
        except Exception as error:          # yaml_edit.ParseError, among others
            raise ComposeError(f"not YAML that compose could read: {error}") from None
        self._content: dict | None = None   # as plain Python, until something is changed

    def text(self) -> str:
        """The file's text, with every change made so far."""
        return str(self.document)

    def content(self) -> dict:
        """The whole file as plain Python, as compose reads it (<<: merges resolved). To look at, not to change."""
        if self._content is None:
            content = self.document.to_python()
            self._content = content if isinstance(content, dict) else {}
        return self._content

    @changes
    def set_top(self, key: str, value: dict) -> None:
        """Set one of the file's own keys (x-...), at its end when it's new; an empty one goes."""
        if value:
            self.document[key] = value
        elif key in self.document.keys():
            self.document.pop(key)

    # -- the stack's name (compose's top-level name:) ----------------------------------

    def name(self) -> str | None:
        return self.content().get("name")

    @changes
    def set_name(self, name: str) -> None:
        """Set the top-level name:, adding it as the file's first key if it isn't there."""
        if "name" in self.document.keys():
            self.document["name"] = name
        else:
            self.document.insert_at_index(0, "name", name)

    # -- services ------------------------------------------------------------------------

    def service_names(self) -> list[str]:
        services = self.content().get("services")
        return list(services) if isinstance(services, dict) else []

    def service(self, name: str) -> dict:
        """One service as plain Python, as compose reads it."""
        return self.content()["services"][name]

    def image(self, service: str) -> str:
        return str(self.service(service).get("image") or "")

    @changes
    def add_service(self, name: str, text: str) -> None:
        """Add a service, given as YAML text: its name, then its body indented under
        it, as it would sit at the top of a file of its own. The text keeps its
        layout; yaml-edit only moves it to the depth of services:."""
        if name in self.service_names():
            raise ComposeError(f"there is already a service called {name!r}")
        snippet = Document.parse(text)
        services = self.document.get("services")
        if services is None or not services.is_mapping():
            self.document["services"] = snippet.root()      # services: was empty
        else:
            services.as_mapping()[name] = snippet.get(name)

    @changes
    def remove_service(self, name: str) -> None:
        self._services().pop(name)

    @changes
    def set_key(self, service: str, key: str, value) -> None:
        """Set one of a service's own keys (image, mem_limit), in place."""
        self._service(service)[key] = value

    # -- a service's environment ---------------------------------------------------------

    def environment(self, service: str) -> dict[str, str | None]:
        """A service's environment as compose reads it, in either form compose
        allows (a map, or a list of NAME=value), with <<: merges resolved.
        Values are text; a name with no value is None."""
        written = self.service(service).get("environment") or {}
        if isinstance(written, list):
            return dict(split_variable(str(item)) for item in written)
        return {str(key): as_text(value) for key, value in written.items()}

    @changes
    def set_variable(self, service: str, name: str, value: str | None) -> None:
        """Set one variable in a service's environment, in the form the file
        already uses. None takes the variable out. Only its own text changes."""
        node = self._service(service).get("environment")
        if node is None:
            if "environment" in self.service(service):
                raise ComposeError(f"{service}'s environment comes from a shared block (<<:); "
                                   "change it there, or give the service its own environment")
            if value is not None:
                self._service(service)["environment"] = {name: value}
            return
        if node.is_sequence():
            self._set_in_list(node.as_sequence(), name, value)
        else:
            self._set_in_map(service, node.as_mapping(), name, value)

    def _set_in_map(self, service, environment, name, value):
        if value is not None:
            environment[name] = value               # inherited through <<:? this overrides it
        elif name in environment.keys():
            environment.pop(name)
        elif name in self.environment(service):
            raise ComposeError(f"{service}'s {name} comes from a shared block (<<:): "
                               "remove it there")

    def _set_in_list(self, environment, name, value):
        items = [str(item) for item in environment.to_python()]
        place = next((i for i, item in enumerate(items) if split_variable(item)[0] == name), None)
        if value is None:
            if place is not None:
                environment.pop(place)
        elif place is None:
            environment.append(f"{name}={value}")
        else:
            environment[place] = f"{name}={value}"

    # -- the env files a service reads (env_file:) ---------------------------------------

    @changes
    def use_env_file(self, old: str | None, new: str) -> list[str]:
        """Every service that reads old (env_file:) reads new instead, in the
        form the file already uses (one name, or a list, whose other entries
        stay). With old None, or read by no service, every service reads new
        (env_file: added where it isn't). Returns the services changed."""
        changed = []
        readers = [name for name in self.service_names() if old is not None and old in self.env_files(name)]
        for name in readers or self.service_names():
            service = self._service(name)
            node = service.get("env_file")
            if node is None:
                if "env_file" in self.service(name):
                    raise ComposeError(f"{name}'s env_file comes from a shared block (<<:): change it there")
                service["env_file"] = new
            elif node.is_sequence():
                items = node.as_sequence()
                written = items.to_python()
                for place, item in enumerate(written):
                    if isinstance(item, dict) and item.get("path") == old:
                        items[place] = {**item, "path": new}
                    elif str(item) == old:
                        items[place] = new
                if not readers and new not in self.env_files(name):
                    items.append(new)
            else:
                service["env_file"] = new
            changed.append(name)
        return changed

    def env_files(self, service: str) -> list[str]:
        """The env files a service reads (env_file:), as they're written."""
        written = self.service(service).get("env_file")
        if written is None:
            return []
        items = written if isinstance(written, list) else [written]
        return [str(item.get("path") if isinstance(item, dict) else item) for item in items]

    # -- a service's volumes -------------------------------------------------------------

    def volumes(self, service: str) -> list[tuple[str, str]]:
        """(source, target) for each of a service's volumes, in either of
        compose's forms ("/volume2/movies:/volume2/movies", or type/source/target).
        Variables are kept as written."""
        found = []
        for volume in self.service(service).get("volumes") or []:
            if isinstance(volume, dict):
                found.append((str(volume.get("source") or ""), str(volume.get("target") or "")))
            else:
                parts = split_outside_variables(str(volume), ":")
                source, target = ("", parts[0]) if len(parts) == 1 else (parts[0], parts[1])
                found.append((source, target))
        return found

    def volumes_as_written(self, service: str) -> list:
        """A service's volumes, each as the file has it."""
        return list(self.service(service).get("volumes") or [])

    @changes
    def add_volume(self, service: str, volume) -> None:
        """Add a volume, after the service's others."""
        node = self._service(service).get("volumes")
        if node is None:
            self._service(service)["volumes"] = [volume]
        else:
            node.as_sequence().append(volume)

    @changes
    def set_volume(self, service: str, index: int, volume) -> None:
        """Replace one of a service's volumes where it is."""
        self._service(service).get("volumes").as_sequence().set(index, volume)

    @changes
    def remove_volume(self, service: str, index: int) -> None:
        """Take one of a service's volumes out."""
        self._service(service).get("volumes").as_sequence().pop(index)

    # -- finding nodes -------------------------------------------------------------------

    def _services(self):
        services = self.document.get("services")
        if services is None or not services.is_mapping():
            raise ComposeError("the file has no services")
        return services.as_mapping()

    def _service(self, name):
        service = self._services().get(name)
        if service is None:
            raise ComposeError(f"there is no service called {name!r}")
        return service.as_mapping()


def split_variable(item: str) -> tuple[str, str | None]:
    """One item of a list-form environment: "NAME=value" -> (NAME, value), "NAME" -> (NAME, None)."""
    name, equals, value = item.partition("=")
    return name, (value if equals else None)


def as_text(value) -> str | None:
    """A map-form environment value as compose passes it on: always text."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def split_outside_variables(text: str, separator: str) -> list[str]:
    """text.split(separator), except inside ${...}: "${X:-/a}:/b" -> ["${X:-/a}", "/b"]."""
    parts, current, depth = [], "", 0
    for i, char in enumerate(text):
        if text.startswith("${", i):
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        if char == separator and not depth:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return parts


def image_name(image: str) -> str:
    """An image's name without registry, folders, tag or variables:
    "${REGISTRY:-}hopper-stack:${STACK_TAG:-latest}" -> "hopper-stack"."""
    plain = "".join(part for part in _without_variables(image))
    return plain.rsplit("/", 1)[-1].split(":", 1)[0].split("@", 1)[0]


def _without_variables(text: str):
    depth = 0
    for i, char in enumerate(text):
        if text.startswith("${", i):
            depth += 1
        if not depth:
            yield char
        if char == "}" and depth:
            depth -= 1
