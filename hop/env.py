"""Env: the env files around a stack, and what may be said of them.

They hold values for the stack's variables, and what the containers read: who to run as, and
secrets. Nobody can tell from outside which of them are secret. So where a stack is written down,
a value is only there if hopper has a place for it, or it plainly isn't one (PUID, PGID, TZ);
anything else is there by its name, ${GOTIFY_TOKEN}.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Mapping

from hopper.spec import settings

from . import blueprint
from .variables import read_env

DOT_ENV = ".env"                                    # the folder's own, which compose reads unasked
KNOWN = tuple(name for name, *_ in blueprint.CONTAINER_VARIABLES if name != "YARD_URL")     # all a hopper reads there


def in_order(wanted: Iterable[str]) -> list[str]:
    """The env files that fill in a stack's ${NAMES}, the last one winning: those its containers read, in their
    order, and before them the folder's own .env, unless it's one of them."""
    names = list(dict.fromkeys(wanted))
    return names if DOT_ENV in names else [DOT_ENV, *names]


@dataclass(frozen=True)
class Env:
    """What the env files say, each by the name the stack has for it, in the order they're read. Never printed: not
    even by repr."""
    files: Mapping[str, Mapping[str, str]] = field(default_factory=dict, repr=False)
    instead: Mapping[str, str] | None = field(default=None, repr=False)     # one file given in place of them all

    @classmethod
    def from_folder(cls, folder: Path, wanted: Iterable[str]) -> Env:
        """The ones in the stack's own folder. Each can use the values of the ones before it, as in compose."""
        files, before = {}, {}
        for name in in_order(wanted):
            if (folder / name).is_file():
                files[name] = read_values([folder / name], before)
                before |= files[name]
        return cls(files)

    @classmethod
    def from_file(cls, path: Path) -> Env:
        """One file for all of them."""
        return cls(instead=read_values([path]))

    def about_to_have(self, values: Mapping[str, str], file: str) -> Env:
        """With values that are about to be added to a file, for what none of these says yet."""
        return replace(self, files={"": values, **self.files, file: self.files.get(file, {})})

    def all_values(self) -> dict[str, str]:
        """What fills in the stack's ${NAMES}."""
        if self.instead is not None:
            return dict(self.instead)
        return {name: value for values in self.files.values() for name, value in values.items()}

    def for_container(self, wanted: list[str]) -> dict[str, str]:
        """What a container reading these env files is given."""
        if self.instead is not None:
            return dict(self.instead) if wanted else {}
        return {name: value for file in wanted for name, value in self.files.get(file, {}).items()}

    def for_json(self, wanted: list[str]) -> dict[str, str]:
        """What a hopper reading these takes from them, fit to be written down."""
        found = {}
        for name, value in self.for_container(wanted).items():
            if is_a_setting(name) or name in settings.NO_SECRET:
                found[name] = value
            elif name in KNOWN and value.strip():
                found[name] = f"${{{name}}}"
        return found


def is_a_setting(name: str) -> bool:
    """One of hopper's own, which the JSON has a value for; a secret of hopper's isn't."""
    return name.startswith("HOPPER_") and name not in settings.SECRETS


def read_values(paths: Iterable[Path], before: Mapping[str, str] | None = None) -> dict[str, str]:
    """NAME=value from env files, later files winning, as compose takes
    several --env-file. A file that isn't there says nothing. before is what
    was read already, for a value written with it."""
    known, values = dict(before or {}), {}
    for path in paths:
        try:
            found = read_env(path.read_text(errors="replace"), known)
        except OSError:
            continue
        known |= found
        values |= found
    return values
