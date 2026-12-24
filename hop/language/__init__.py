"""The .hop language: a stack written in it, compiled to a compose file.
docs/language.md is the language itself.

    pdf.hop
       │ 1 tokens   words with a kind, a line and a column, quoted or not    tokens.py
       │ 2 parse    a tree: header, declarations, graph lines                 parse.py
       │ 3 names    every name resolved: bindings flattened, folders traced   names.py
       │ 4 facts    graph lines merged into facts about each hopper           facts.py
       │ 5 build    the facts replayed as board actions → Stack (model.py)    build.py
       │ 6 check    checks.check_stack plus .hop's own, cited by line         checks.py
       ▼ 7 write   templates + translate → pdf.yaml                           here

Stages 1 to 4 know nothing of compose; 5 to 7 are the rest of hop
(the model is the intermediate form, the board's actions the code
generation): the pic → troff arrangement, a little language that writes
another program's input, and that input stays the truth. After the first
compile the YAML is the stack, edited on the board as any stack: nothing
writes back to the .hop.

An error (HopError) means nothing is built. A problem means the file is
written but Check and Deploy refuse it. Warnings and notes never stop anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Callable

from .. import blueprint
from ..compose import ComposeFile
from ..model import Mount, Stack
from ..templates import DEFAULT_SETUP, Setup
from ..translate import read_stack, write_stack
from .build import Built, as_typed, build, for_compose
from .checks import check, read_values
from .facts import gather
from .mistakes import HopError, Mistake
from .names import Names, resolve
from .parse import parse
from .printer import UNNAMED, own_settings, workspace_by_hand
from .tokens import tokens

__all__ = ["Compiled", "HopError", "Mistake", "compile_hop", "looks_like_hop"]


@dataclass
class Compiled:
    text: str                   # the compose file
    stack: Stack
    mistakes: list[Mistake] = field(default_factory=list)   # problems, warnings, notes

    @property
    def problems(self) -> list[Mistake]:
        return [mistake for mistake in self.mistakes if mistake.level == "problem"]


FIRST_LINE = re.compile(r"(stack|name)(?!\S)(?!\s*:)")      # name media, never name: media


def looks_like_hop(text: str) -> bool:
    """Whether text is a .hop file rather than a compose file: its first line
    that isn't blank or a comment is `stack NAME` or `name NAME`, which no compose
    file starts with (its own is `name: NAME`)."""
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("//"):
            return FIRST_LINE.match(line) is not None
    return False


def compile_hop(text: str, file: str = "stack.hop", folder: Path | None = None,
                find_processor: Callable[[str], str | None] | None = None,
                setup: Setup = DEFAULT_SETUP, onto: str | None = None,
                env_file: Path | None = None) -> Compiled:
    """Compile a .hop file's text. folder is where it sits (the stacks folder),
    for its env file; without one, the env file isn't read. env_file is read
    instead of the one the .hop names. find_processor says
    whether a catalog of processors has a name (None: there's no catalog).

    onto is a compose file to write the stack into, in place (the hop tab's
    Edit): what the .hop says changes there, as the board's actions would, and
    nothing else. Without it, a new file is written."""
    program = parse(tokens(text))
    names = resolve(program, find_processor)
    facts = gather(program, names)
    setup = replace(setup, env_file=names.env or setup.env_file)
    env_line = program.env.line if program.env else None

    mistakes: list[Mistake] = []
    values: dict[str, str] = {}
    if env_file is not None:
        values = read_values([Path(env_file)])
        required_values(names, values, str(env_file))
    elif folder is not None:
        env_path = Path(folder) / setup.env_file
        values = read_values([Path(folder) / ".env", env_path])
        if not env_path.is_file():
            mistakes.append(Mistake("warning", f"{setup.env_file} isn't there yet: the hoppers read PUID "
                                               "and PGID from it, and compose needs it before deploying",
                                    env_line))
        required_values(names, values, setup.env_file)

    built = build(names, facts, str(Path(file).with_suffix(".yaml")), setup)
    mistakes += built.mistakes
    mistakes += check(built.stack, names, facts, values)
    mistakes.sort(key=lambda mistake: (mistake.line or 0))
    text = write(built, file, setup) if onto is None else write_onto(built, onto, setup)
    return Compiled(text, built.stack, mistakes)


def required_values(names: Names, values: dict[str, str], env_file: str) -> None:
    """A required <NAME> the file uses needs a value in the env file: the one
    thing compose could refuse that the compiler can't settle itself."""
    used = [folder.root for folder in names.folders.values()]
    used += [processor.source or "" for processor in names.processors.values()]
    used += [step[0] for hopper in names.hoppers.values() for step in hopper.steps if step]
    errors = []
    for variable in names.variables.values():
        if not variable.declared and not values.get(variable.name):
            errors.append(Mistake("error", f"a short name is written through ${{{variable.name}}}, and "
                                           f"{env_file} gives it no value: set {variable.name}= there "
                                           "(the organization's address), or declare "
                                           f"<{variable.name}> = https://...", None))
        elif variable.default is None and not values.get(variable.name) \
                and any(variable.spelled in text for text in used):
            errors.append(Mistake("error", f"<{variable.name}> is required, and {env_file} gives it no "
                                           f"value: compose would refuse the file. Set {variable.name}= "
                                           f"there, or give it a default (<{variable.name}> = /path)",
                                  variable.line))
    if errors:
        raise HopError(errors)


def write_onto(built: Built, text: str, setup: Setup) -> str:
    """The stack written into a compose file that's there, in place
    (translate.write_stack): hoppers it no longer has removed, new ones added,
    settings changed where they differ. A hopper's own settings are set; one
    the .hop no longer says goes, unless hop couldn't have said it (it names a
    compose variable). Everything else in the file stays as it was, comments
    and all."""
    stack = built.stack
    stack.source = text
    services_before = set(ComposeFile(text).service_names())
    before = read_stack(text)
    keep_as_written(stack, before)
    if before.name is None and stack.name == UNNAMED:
        stack.name = None                    # a file without a name: the printer's stand-in
    compose = ComposeFile(write_stack(stack, setup))
    old_by_service = {old.service: old for old in before.hoppers}
    for hopper in stack.hoppers:
        settings = built.settings.get(hopper.name, {})
        now = compose.environment(hopper.service)
        if hopper.service in old_by_service:
            move_mounts(compose, hopper, old_by_service[hopper.service])
        if hopper.service in services_before:
            said, _ = own_settings(now)
            for name in said.keys() - settings.keys():
                compose.set_variable(hopper.service, name, None)
        for name, value in settings.items():
            if now.get(name) != for_compose(value):         # the same value keeps its quoting and lines
                compose.set_variable(hopper.service, name, for_compose(value))
    return compose.text()


def move_mounts(compose: ComposeFile, hopper, old) -> None:
    """An existing hopper's shares follow its folders: a share it mounted for a
    folder it no longer has (a misspelled one, corrected in the .hop) is
    replaced where it was by the one its folders are in now, or taken out;
    one they need that's missing is added. Only mounts at their own path are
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
    missing = [source for source in needed if source not in own]
    stale = [index for index, source in present
             if source not in needed and any(holds(source, folder) for folder in before)
             and not any(holds(source, folder) for folder in after)]
    for index, source in zip(stale, missing):
        compose.set_volume(hopper.service, index, f"{source}:{source}")
    for index in reversed(stale[len(missing):]):
        compose.remove_volume(hopper.service, index)
    for source in missing[len(stale):]:
        compose.add_volume(hopper.service, f"{source}:{source}")


def keep_as_written(stack: Stack, before: Stack) -> None:
    """What the .hop says as the file already does, in other words, keeps the
    file's words: an output written relative to the input (sorted), or left to
    hopper's default, is the same folder as the absolute path hop writes; a
    processor left unset is hopper's move, which hop always names. And what hop
    has no words for stays: a workspace set by hand, a compose variable in an
    argument (printed as its text, which is how the .hop gives it back)."""
    old_by_service = {old.service: old for old in before.hoppers}
    for hopper in stack.hoppers:
        old = old_by_service.get(hopper.service)
        if old is None:
            continue
        if workspace_by_hand(old):
            hopper.workspace = old.workspace
        if typed_the_same(blueprint.PROCESS, old.process, hopper.process):
            hopper.process = old.process
        if typed_the_same(blueprint.POSTPROCESS, old.postprocess, hopper.postprocess):
            hopper.postprocess = old.postprocess
        if old.input != hopper.input:
            continue
        if old.output_folder == hopper.output_folder:
            hopper.output = old.output
        if old.unprocessed_folder == hopper.unprocessed_folder:
            hopper.unprocessed = old.unprocessed
        if old.process is None and blueprint.same_meaning(blueprint.PROCESS, hopper.process, "move"):
            hopper.process = None


def typed_the_same(setting: str, old: str | None, new: str | None) -> bool:
    """Whether a command in the file and one from the .hop are the same words in a .hop."""
    return old is not None and new is not None and blueprint.same_meaning(setting, as_typed(old), as_typed(new))


def write(built: Built, file: str, setup: Setup) -> str:
    """Stage 7: the compose file. The hoppers in the order they're declared,
    each one's own settings set on its service after it's written."""
    text = write_stack(built.stack, setup)
    compose = ComposeFile(text)
    for hopper in built.stack.hoppers:
        for name, value in built.settings.get(hopper.name, {}).items():
            compose.set_variable(hopper.service, name, for_compose(value))
    return f"# written by hop from {Path(file).name}: from here on, this file is the stack\n" \
        + compose.text()
