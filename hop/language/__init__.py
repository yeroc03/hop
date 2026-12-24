"""The .hop language: a stack written in it, compiled to a compose file.
docs/language.md is the language itself.

    pdf.hop
       │ 1 tokens   words with a kind, a line and a column, quoted or not    tokens.py
       │ 2 parse    a tree: header, declarations, graph lines                 parse.py
       │ 3 names    every name resolved: bindings flattened, folders traced   names.py
       │ 4 facts    graph lines merged into facts about each hopper           facts.py
       │ 5 build    the facts replayed as board actions → Stack (model.py)    build.py
       │ 6 check    checks.check_stack plus .hop's own, cited by line         checks.py
       ▼ 7 write    the Stack as a compose file → pdf.yaml                    write.py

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
from pathlib import Path
from typing import Callable

from ..model import Stack
from ..templates import DEFAULT_SETUP, Setup
from .build import build
from .checks import check, read_values
from .facts import gather
from .mistakes import HopError, Mistake
from .names import Names, resolve
from .parse import Program, parse
from .tokens import tokens
from .write import write, write_onto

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
    values, mistakes = env_values(program, names, setup, folder, env_file)
    built = build(names, facts, str(Path(file).with_suffix(".yaml")), setup)
    mistakes += built.mistakes
    mistakes += check(built.stack, names, facts, values)
    if onto is None:
        text = write(built, file, setup)
    else:
        text, changed = write_onto(built, onto, setup)
        mistakes += changed
    mistakes.sort(key=lambda mistake: (mistake.line or 0))
    return Compiled(text, built.stack, mistakes)


def env_values(program: Program, names: Names, setup: Setup, folder: Path | None,
               env_file: Path | None) -> tuple[dict[str, str], list[Mistake]]:
    """What the env files give the stack's variables: env_file's, else those of the one the .hop
    names and the .env beside it, else nothing (there's no folder to look in)."""
    if env_file is not None:
        values = read_values([Path(env_file)])
        required_values(names, values, str(env_file))
        return values, []
    if folder is None:
        return {}, []
    env_path = Path(folder) / setup.env_file
    values = read_values([Path(folder) / ".env", env_path])
    mistakes = []
    if not env_path.is_file():
        mistakes.append(Mistake("warning", f"{setup.env_file} isn't there yet: the hoppers read PUID "
                                           "and PGID from it, and compose needs it before deploying",
                                program.env.line if program.env else None))
    required_values(names, values, setup.env_file)
    return values, mistakes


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
