"""Stage 6: the stack as hop's own Stack, which its checks ask and its compose file is written from.

All of it is in the .stack (stage 5). What's added here is compose's: a service for each hopper,
mounting the shares its folders are in; ${BOOKS} written with its default, ${BOOKS:-/volume2/books};
every other $ doubled; and the folders a hopper fed by another has by itself, for a hopper from
before 0.12, which would put them among the stack's own.

This goes when the checks and the compose file are the .stack's too.
"""
from __future__ import annotations

import os.path
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from hopper.spec import contract, folders

from .. import blueprint, edits
from ..edits import EditError
from ..model import Mount, Stack
from ..templates import DEFAULT_SETUP, Setup
from ..variables import spelled
from . import preprocessor
from .design import Designed, design_of
from .facts import Facts
from .mistakes import error, error_at
from .names import Names


@dataclass
class Built:
    stack: Stack
    settings: dict[str, dict[str, str]] = field(default_factory=dict)   # each hopper's, besides its folders and commands


def build(names: Names, facts: Facts, file: str, setup: Setup = DEFAULT_SETUP, designed: Designed | None = None) -> Built:
    designed = designed or design_of(names, facts)
    as_compose = {name: f"${{{name}}}" if default is None else f"${{{name}:-{default}}}"
                  for name, default in designed.design.variables.items()}
    as_compose |= {variable.name: variable.spelled for variable in names.variables.values()}
    try:
        stack = edits.new_stack(names.stack, file, setup)
    except EditError as refused:
        raise error(str(refused), 1) from None
    for item in designed.design.hoppers:
        plan = facts.plans[item["name"]]
        try:
            add(stack, item, designed.roots[plan.name], as_compose, plan.fed_by is not None, setup)
        except EditError as refused:
            raise error_at(str(refused), plan.hopper) from None
    settings = {plan.name: preprocessor.in_order({**plan.preprocessor, **plan.hopper.settings})
                for plan in facts.plans.values()}
    return Built(stack, settings)


def add(stack: Stack, item: dict[str, Any], roots: list[str], as_compose: dict[str, str], is_fed: bool, setup: Setup) -> None:
    """One hopper, from its item in the .stack."""
    def text(value: str | None) -> str | None:
        return None if value is None else spelled(value, as_compose)

    watched, aside, workspace = item.get("input"), item.get("unprocessed"), item.get("workspace")
    if is_fed:
        aside = aside or folders.beside(watched, folders.UNPROCESSED)
        workspace = workspace or folders.beside(watched, folders.default_workspace(item["name"]))
    if len(roots) > 1 and len({folders.share(root) for root in roots}) == 1 and folders.share(roots[0]):
        roots = [os.path.commonpath(roots)]                 # two folders of one share: files are renamed between them
    steps = item.get("postprocess", [])
    hopper = edits.add_hopper(stack, item["name"], text(roots[0]), setup=setup)
    hopper.input, hopper.output, hopper.unprocessed, hopper.workspace = map(
        text, (watched, item.get("output"), aside, workspace))
    hopper.process = text(process_line(item["process"]))
    hopper.postprocess = text(steps_lines(steps))
    for root in map(text, roots[1:]):
        hopper.mounts.append(Mount(root, root))
    for one in (item["process"], *steps):                   # code you're working on, at its own path
        path = text(one.get("location"))
        if one["kind"] == contract.PATH and not any(at_its_own_path(path, mount) for mount in hopper.mounts):
            hopper.mounts.append(Mount(path, path))


def at_its_own_path(path: str, mount: Mount) -> bool:
    """Whether a mount already shows path at its own path: a share holding a step's file."""
    return mount.source == mount.target and PurePosixPath(path).is_relative_to(mount.source)


def command_line(said: dict[str, Any]) -> str:
    """A processor or a step as one of hopper's command lines, quoted only where its split needs it."""
    return " ".join(blueprint.quote(word) for word in (said.get("name") or said["location"], *said.get("arguments", [])))


def process_line(said: dict[str, Any]) -> str:
    """HOPPER_PROCESS: move's rules one a line."""
    if said.get("name") == contract.MOVE:
        return blueprint.write_move(contract.MOVE, blueprint.move_rules(said.get("arguments", [])))
    return command_line(said)


def steps_lines(steps: list[dict[str, Any]]) -> str | None:
    """HOPPER_POSTPROCESS: one a line, as the owner writes them, but for a delete after a single other."""
    lines = [command_line(step) for step in steps]
    return ("; " if len(lines) == 2 and lines[1] == blueprint.DELETE_STEP else ";\n").join(lines) or None
