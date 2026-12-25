"""Env: the env files around a stack, and what may be said of them.

They hold values for the stack's variables, and what the containers read: who to run as, and
secrets. Nobody can tell from outside which of them are secret. So where a stack is written down,
a value is only there if hopper has a place for it, or it plainly isn't one (PUID, PGID, TZ);
anything else is there by its name, ${GOTIFY_TOKEN}.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from hopper.spec import settings

from . import blueprint
from .variables import read_env

DOT_ENV = ".env"                                    # fills in variables; no container reads it
KNOWN = tuple(name for name, *_ in blueprint.CONTAINER_VARIABLES if name != "YARD_URL")     # all a hopper reads there


@dataclass(frozen=True)
class Env:
    """What the env files say, each by the name the stack has for it. Never printed: not even by repr."""
    files: Mapping[str, Mapping[str, str]] = field(default_factory=dict, repr=False)
    instead: Mapping[str, str] | None = field(default=None, repr=False)     # one file given in place of them all

    @classmethod
    def beside(cls, folder: Path, wanted: Iterable[str]) -> Env:
        """The ones in the stack's own folder: compose's .env, and the ones its containers read."""
        return cls({name: read_values([folder / name]) for name in {DOT_ENV, *wanted} if (folder / name).is_file()})

    @classmethod
    def of_file(cls, path: Path) -> Env:
        """One file for all of them."""
        return cls(instead=read_values([path]))

    def gives(self, wanted: list[str]) -> dict[str, str]:
        """What a container reading these env files is given."""
        if self.instead is not None:
            return dict(self.instead) if wanted else {}
        return {name: value for file in wanted for name, value in self.files.get(file, {}).items()}

    def gives_a_hopper(self, wanted: list[str]) -> dict[str, str]:
        """What a hopper reading these takes from them, fit to be written down."""
        found = {}
        for name, value in self.gives(wanted).items():
            if is_a_setting(name) or name in settings.NO_SECRET:
                found[name] = value
            elif name in KNOWN and value.strip():
                found[name] = f"${{{name}}}"
        return found

    def fills(self, wanted: list[str]) -> dict[str, str]:
        """What compose fills ${NAMES} in with, for a service reading these."""
        return {**self.files.get(DOT_ENV, {}), **(self.instead or {}), **self.gives(wanted)}

    def all(self) -> dict[str, str]:
        """Everything in them."""
        return self.fills([name for name in self.files if name != DOT_ENV])


def is_a_setting(name: str) -> bool:
    """One of hopper's own, which the JSON has a value for; a secret of hopper's isn't."""
    return name.startswith("HOPPER_") and name not in settings.SECRETS


def read_values(paths: Iterable[Path]) -> dict[str, str]:
    """NAME=value from env files, later files winning, as compose takes
    several --env-file. A file that isn't there says nothing."""
    values: dict[str, str] = {}
    for path in paths:
        try:
            values |= read_env(path.read_text(errors="replace"), values)
        except OSError:
            continue
    return values
