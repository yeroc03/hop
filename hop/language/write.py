"""Stage 7: the stack as a compose file.

    write        a new file
    write_onto   into a file that's there, in place: what was edited in the .hop, and nothing else

Most of it is templates' and translate's. What's here is what they don't know of: the
settings a hopper has besides its folders and its commands (build's phase 5), and which
of the file's own words to leave alone.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from hopper.spec import contract

from .. import blueprint, variables
from ..compose import ComposeFile
from ..model import Hopper, Mount, Stack
from ..templates import Setup
from ..translate import read_stack, write_stack
from ..variables import as_typed, for_compose
from .build import Built, build
from .facts import gather
from .mistakes import HopError, Mistake
from .names import resolve
from .parse import parse
from .printer import own_settings, print_hop, workspace_by_hand
from .tokens import tokens


def write(built: Built, file: str, setup: Setup) -> str:
    """A new compose file. The hoppers in the order they're declared, each one's own settings set
    on its service after it's written."""
    text = write_stack(built.stack, setup)
    compose = ComposeFile(text)
    for hopper in built.stack.hoppers:
        for name, value in built.settings.get(hopper.name, {}).items():
            compose.set_variable(hopper.service, name, for_compose(value))
    return f"# written by hop from {Path(file).name}: from here on, this file is the stack\n" \
        + compose.text()


def write_onto(built: Built, text: str, setup: Setup) -> tuple[str, list[Mistake]]:
    """The stack written into a compose file that's there, in place (translate.write_stack), and
    what's worth knowing about it.

    Three are compared, as git merges: the file, what hop said of it (as_hop_says), and what the
    .hop says now. Where the last two are the same nobody edited anything, and the file's own words
    stay, whether hop has words for them or not. Only what was edited is written."""
    stack, before = built.stack, read_stack(text)
    was = as_hop_says(text, before, setup)
    stack.source = text
    if stack.name == was.stack.name:
        stack.name = before.name
    mistakes: list[Mistake] = []
    there = [hopper for hopper in stack.hoppers if before.has_hopper(hopper.name)]
    for hopper in there:
        old = before.hopper(hopper.name)
        hopper.service = old.service
        keep_folders(hopper, was.stack.hopper(hopper.name), old)
        mistakes += keep_workspace(hopper, was.stack.hopper(hopper.name), old)
        mistakes += keep_commands(hopper, was.stack.hopper(hopper.name), old)
    compose = ComposeFile(write_stack(stack, setup))
    for hopper in there:
        move_mounts(compose, hopper, before.hopper(hopper.name), was.stack.hopper(hopper.name))
    for hopper in stack.hoppers:
        set_own(compose, hopper.service, built.settings.get(hopper.name, {}), was.settings.get(hopper.name, {}))
    return compose.text(), mistakes


def as_hop_says(text: str, stack: Stack, setup: Setup) -> Built:
    """A compose file's stack as hop says it: printed, and compiled back. What hop has no words for
    isn't there. A file whose printed form doesn't compile is taken to say what it says."""
    compose = ComposeFile(text)
    try:
        program = parse(tokens(print_hop(stack, compose=compose)))
        names = resolve(program)
        return build(names, gather(program, names), stack.file or "", setup)
    except HopError:
        return Built(stack, {hopper.name: own_settings(compose.environment(hopper.service))[0]
                             for hopper in stack.hoppers})


def keep_folders(hopper: Hopper, was: Hopper, old: Hopper) -> None:
    """The file's own words for each folder the .hop still says, or says in other words (left to
    hopper's default, or written beside the input: sorted)."""
    if hopper.input == was.input:
        hopper.input = old.input
    for name in ("output", "unprocessed"):
        new, before = getattr(hopper, name), getattr(old, f"{name}_folder")
        if new != getattr(was, name) and getattr(hopper, f"{name}_folder") != before:
            continue                                    # edited
        setattr(hopper, name, getattr(old, name))
        if new is not None and getattr(hopper, f"{name}_folder") != before:
            setattr(hopper, name, new)                  # it was beside the input (sorted), which has moved


def keep_workspace(hopper: Hopper, was: Hopper, old: Hopper) -> list[Mistake]:
    """hop has no words for a workspace: one set by hand stays, unless the hopper has left its share."""
    by_hand = workspace_by_hand(old)
    if by_hand and old.share and old.share != hopper.share and old.share.holds(PurePosixPath(old.workspace)):
        return [Mistake("warning", f"#{hopper.name}'s HOPPER_WORKSPACE, {old.workspace}, was in the share "
                                   "it left: it has hopper's own again")]
    if by_hand or hopper.workspace == was.workspace:
        hopper.workspace = old.workspace
    return []


def keep_commands(hopper: Hopper, was: Hopper, old: Hopper) -> list[Mistake]:
    """The file's own words for the processor and the steps, when the .hop still says them. In one
    that was edited, the compose variables the file has stay. A warning when it had anything else
    hop can't say, since the edit replaces that."""
    mistakes = []
    for name, setting in (("process", blueprint.PROCESS), ("postprocess", blueprint.POSTPROCESS)):
        new, said, there = getattr(hopper, name), getattr(was, name), getattr(old, name)
        if blueprint.same_meaning(setting, new, said) or blueprint.same_meaning(setting, new, there):
            setattr(hopper, name, there)
            continue
        setattr(hopper, name, with_variables(new, there))
        if there and not blueprint.same_meaning(setting, with_variables(said, there), there):
            mistakes.append(Mistake("warning", f"#{hopper.name}'s {setting} in the file, `{' '.join(there.split())}`, "
                                               "said something hop can't: this edit replaces all of it"))
    return mistakes


def with_variables(new: str | None, old: str | None) -> str | None:
    """A command from the .hop, each argument that's a compose variable in the file made one again:
    in a .hop ${KEY} is text, so its $ was doubled."""
    try:
        words = [word for command in contract.split_commands(old or "") for word in command[1:]]
    except contract.ContractError:
        return new
    for word in words:
        if new and variables.names(word):
            as_text = for_compose(blueprint.quote(as_typed(word)))
            new = re.sub(rf"(?<!\S){re.escape(as_text)}(?=[\s;]|$)", lambda _: blueprint.quote(word), new)
    return new


def set_own(compose: ComposeFile, service: str, settings: dict[str, str], was: dict[str, str]) -> None:
    """A hopper's own settings: the ones the .hop says otherwise than it did are set, and the ones
    it no longer says go."""
    there = compose.environment(service)
    for name in was.keys() - settings.keys():
        compose.set_variable(service, name, None)
    for name, value in settings.items():
        if value != was.get(name) and there.get(name) != for_compose(value):
            compose.set_variable(service, name, for_compose(value))


def move_mounts(compose: ComposeFile, hopper: Hopper, old: Hopper, was: Hopper) -> None:
    """An existing hopper's shares follow its folders: a share it mounted for a
    folder it no longer has (a misspelled one, corrected in the .hop) is
    replaced where it was by the one its folders are in now, or taken out;
    one the edit needs that's missing is added. Only mounts at their own path are
    shares; and only a share that held one of the hopper's old folders and
    holds none of its new ones is replaced, so a mount added by hand for
    something else stays."""
    def folders(of) -> list[PurePosixPath]:
        found = [of.input_folder, of.output_folder, of.unprocessed_folder]
        if of.workspace:
            found.append(PurePosixPath(of.workspace))
        return [folder for folder in found if folder is not None]

    def holds(source: str, folder: PurePosixPath) -> bool:
        return folder == PurePosixPath(source) or folder.is_relative_to(PurePosixPath(source))

    before, after = folders(old), folders(hopper)
    needed = [mount.source for mount in hopper.mounts if mount.source == mount.target]
    present = [(index, Mount(source, target).source) for index, (source, target)
               in enumerate(compose.volumes(hopper.service))]
    own = {source for _, source in present}
    edited = [mount for mount in hopper.mounts if mount not in was.mounts]
    missing = [mount.source for mount in edited if mount.source == mount.target and mount.source not in own]
    stale = [index for index, source in present
             if source not in needed and any(holds(source, folder) for folder in before)
             and not any(holds(source, folder) for folder in after)]
    for index, source in zip(stale, missing):
        compose.set_volume(hopper.service, index, f"{source}:{source}")
    for index in reversed(stale[len(missing):]):
        compose.remove_volume(hopper.service, index)
    for source in missing[len(stale):]:
        compose.add_volume(hopper.service, f"{source}:{source}")
