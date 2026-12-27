"""Stack: a stack in hand, whatever it was read from.

It's two things together, kept apart inside: what a .stack says (hopper's own ``Design``), and
what its env file gives the variables in it. It has a method for each thing to make of a stack:

    stack = Stack.open("media.stack")           or a .hop, a .json, a .graph, a compose file
    stack.save("copy.stack")
    stack.to_json()                             resolved: real folders, every default
    stack.only("movies").to_json()              what that one hopper runs from
    stack.to_yaml(), to_hop(), to_mermaid()

The env file holds secrets. Its values are never printed, nor saved (env.py): only to_json fills
any in, and only where one may be. A stack opens without an env file, and needs it only there.

What a hopper is isn't said here, and never is: it's hopper's to say (test_boundaries).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

from hopper.spec import design, graph, resolved, settings
from hopper.spec.contract import ContractError, Hopper
from hopper.spec.design import Design
from hopper.spec.resolved import Resolved

from . import rules, yaml
from .drawing import mermaid
from .env import KNOWN, Env
from .language.printer import print_hop
from .templates import DEFAULT_SETUP


@dataclass(frozen=True)
class Stack:
    design: Design
    env: Env = field(default_factory=Env)

    @classmethod
    def open(cls, path: str | Path, env_file: str | Path | None = None) -> Stack:
        """A stack from its file, with the values of env_file, or of the env files beside it. What's wrong with it
        is formats.read's to say. Raises what that does."""
        from .formats import read
        return read(Path(path).read_text(), Path(path).name, Path(path).parent, Path(env_file) if env_file else None).stack

    @classmethod
    def of(cls, design: Design, folder: Path | None = None, env_file: Path | None = None) -> Stack:
        """A design with its values: env_file's, or those of the env files in its folder."""
        if env_file is not None:
            return cls(design, Env.from_file(env_file))
        return cls(design, Env.from_folder(folder, env_files_in(design)) if folder else Env())

    @property
    def name(self) -> str:
        return self.design.name

    @property
    def hoppers(self) -> list[str]:
        """Its hoppers, by name."""
        return [hopper["name"] for hopper in self.design.hoppers]

    def only(self, name: str) -> Stack:
        """The stack with one of its hoppers, and the variables that one uses."""
        found = [hopper for hopper in self.design.hoppers if hopper["name"] == name]
        if not found:
            raise ContractError(f"there's no hopper called {name} in {self.name}, only {', '.join(self.hoppers)}")
        used = set(design.VARIABLE.findall(json.dumps(found)))
        variables = {name: default for name, default in self.design.variables.items() if name in used}
        return replace(self, design=Design(self.name, tuple(found), variables))

    # -- what's asked of it ---------------------------------------------------------------------------

    def graph(self) -> graph.Graph:
        """How its hoppers join (hopper.spec.graph)."""
        return graph.to_graph(self.design, self.env.all_values())

    def problems(self) -> list[rules.Problem]:
        """What's wrong with it, by the rules of a stack."""
        return rules.check(self.design, self.env.all_values())

    def missing(self) -> list[str]:
        """The variables nothing gives a value."""
        return [name for name, value in design.known_values(self.design, self.env.all_values()).items() if value is None]

    # -- the forms ------------------------------------------------------------------------------------

    def to_stack(self) -> str:
        """The text of a .stack."""
        return design.write(self.design)

    def to_json(self) -> str:
        """The text of a .json: nothing left to fill in, and what the env file gives each hopper in it.
        Raises ContractError when a variable has no value, or a hopper isn't finished."""
        found = design.resolve(self.design, self.env.all_values())
        return resolved.write(Resolved(self.name, tuple(map(self.with_env, found.hoppers))))

    def with_env(self, hopper: Hopper) -> Hopper:
        """A hopper with what its env file gives it (PUID, ${APPRISE_URLS} ...), under what it says itself."""
        given = self.env.for_json(env_files_of(hopper.docker))
        return replace(hopper, settings={**given, **hopper.settings})

    def to_yaml(self, **how: Any) -> str:
        """The text of a compose file (yaml.write)."""
        return yaml.write(self.design, **how)

    def to_hop(self, **how: Any) -> str:
        """The text of a .hop (printer.print_hop)."""
        return print_hop(self.design, **how)

    def to_graph(self) -> str:
        """The text of a .graph."""
        return graph.write(self.graph())

    def to_mermaid(self) -> str:
        """A diagram."""
        return mermaid(self.graph())

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_stack())


def env_files_of(docker: Mapping[str, Any]) -> list[str]:
    """The env files a hopper's container reads."""
    files = docker.get("env_file") or DEFAULT_SETUP.env_file
    return files if isinstance(files, list) else [files]


def env_files_in(design: Design) -> list[str]:
    """Every env file its hoppers read."""
    return list(dict.fromkeys(file for hopper in design.hoppers for file in env_files_of(hopper.get("docker", {}))))


def as_designed(design: Design) -> Design:
    """What a .json says, as somebody would design it: without the defaults, all of which are written in it, and
    without what a hopper reads from its env file by itself."""
    return replace(design, hoppers=tuple(map(_as_designed, design.hoppers)))


def _as_designed(item: Mapping[str, Any]) -> dict[str, Any]:
    def chosen(part: Mapping[str, Any], place: str) -> dict[str, Any]:
        usual = {setting.key: _in_json(setting) for setting in settings.of(place)}
        return {key: value for key, value in part.items() if value != usual.get(key, _NONE) and (key, value) != ("arguments", [])}
    found = {**item, "preprocess": chosen(item.get("preprocess", {}), settings.PREPROCESS),
             "process": chosen(item.get("process", {}), settings.PROCESS),
             "postprocess": [chosen(step, settings.POSTPROCESS) for step in item.get("postprocess", [])],
             "environment": {name: value for name, value in item.get("environment", {}).items()
                             if not (name in KNOWN and value == f"${{{name}}}")}}
    return {key: value for key, value in found.items() if value not in ({}, [])}


_NONE = object()


def _in_json(setting: settings.Setting) -> Any:
    """A setting's default as a .json has it."""
    if isinstance(setting.default, tuple):
        return sorted(setting.default)
    return setting.default * setting.seconds if setting.seconds else setting.default
