"""Stack: a stack in hand, whatever it was read from.

It's two things together, kept apart inside: what a .stack says (hopper's own ``Design``), and
what its env file gives the variables in it. It has a method for each thing to make of a stack:

    stack = Stack.open("media.stack")           or a .hop, or a .json
    stack.save("copy.stack")
    stack.to_json()                             resolved: real folders, every default
    stack.only("movies").to_json()              what that one hopper runs from

The env file holds secrets. Its values are never printed, nor saved (env.py): only to_json fills
any in, and only where one may be. A stack opens without an env file, and needs it only there.

What a hopper is isn't said here, and never is: it's hopper's to say (test_boundaries).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

from hopper.spec import design, resolved
from hopper.spec.contract import ContractError, Hopper
from hopper.spec.design import Design
from hopper.spec.resolved import Resolved

from .env import Env
from .language import design_hop, looks_like_hop
from .templates import DEFAULT_SETUP


@dataclass(frozen=True)
class Stack:
    design: Design
    env: Env = field(default_factory=Env)

    @classmethod
    def open(cls, path: str | Path, env_file: str | Path | None = None) -> Stack:
        """A stack from its file, with the values of env_file, or of the env files beside it."""
        path = Path(path)
        return cls.read(path.read_text(), path.parent, env_file)

    @classmethod
    def read(cls, text: str, folder: Path | None = None, env_file: str | Path | None = None) -> Stack:
        """A stack from its text: a .stack's, a .json's or a .hop's. folder is where its env files are.
        Raises ContractError, or a .hop's HopError."""
        found = design_hop(text).design if looks_like_hop(text) else design.read(text)
        env = Env.of_file(Path(env_file)) if env_file else \
            Env.beside(folder, [env_file_of(hopper.get("docker", {})) for hopper in found.hoppers]) if folder else Env()
        return cls(found, env)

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

    def to_stack(self) -> str:
        """The text of a .stack."""
        return design.write(self.design)

    def to_json(self) -> str:
        """The text of a .json: nothing left to fill in, and what the env file gives each hopper in it.
        Raises ContractError when a variable has no value, or a hopper isn't finished."""
        found = design.resolve(self.design, self.env.all())
        return resolved.write(Resolved(self.name, tuple(map(self.with_env, found.hoppers))))

    def with_env(self, hopper: Hopper) -> Hopper:
        """A hopper with what its env file gives it (PUID, ${APPRISE_URLS} ...), under what it says itself."""
        given = self.env.gives_a_hopper([env_file_of(hopper.docker)])
        return replace(hopper, settings={**given, **hopper.settings})

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_stack())


def env_file_of(docker: Mapping[str, Any]) -> str:
    """The env file a hopper's container reads."""
    return docker.get("env_file") or DEFAULT_SETUP.env_file
