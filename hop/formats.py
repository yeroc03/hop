"""Formats: the forms a stack can be in, and going from one to another.

    stack      .stack               the stack itself                       read, written
    hop        .hop                 the language (language/)               read, written
    compose    .yaml .yml           a compose file (yaml.py)               read, written
    json       .json                resolved: nothing left to fill in      read, written
    graph      .graph               its graph (hopper.spec.graph)          read, written
    mermaid    .mmd .mermaid        the same as a diagram (drawing.py)     written

Every form is read into a Stack, and written from one: none by way of another. What a form has no room for
is said, as a note: nothing is left out quietly.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Mapping

from hopper.spec import design, graph
from hopper.spec import resolved as spec
from hopper.spec.contract import ContractError
from hopper.spec.design import Design

from . import blueprint, yaml
from .env import KNOWN
from .language import HopError, Mistake, compile_hop, looks_like_hop
from .language.names import Variable
from .language.printer import names_in, print_hop
from .merge import merge
from .stack import Stack, as_designed, env_files_in, env_files_of
from .templates import DEFAULT_SETUP, Setup

STACK, HOP, COMPOSE, JSON, GRAPH, MERMAID = "stack", "hop", "compose", "json", "graph", "mermaid"
FORMATS = {STACK: (".stack",), HOP: (".hop",), COMPOSE: (".yaml", ".yml"), JSON: (".json",), GRAPH: (".graph",),
           MERMAID: (".mmd", ".mermaid")}
HOLDS_LESS = (HOP, JSON)                # written over a file, only what was changed in them is
ONLY_WRITTEN = {MERMAID: "a diagram is only written: it leaves out most of the stack"}


class FormatError(Exception):
    """The stack can't be read from this, or said in the other form. The message says why."""


def format_of(name: str | Path) -> str | None:
    """The form a file is in, by its extension (the longest that fits); None: it doesn't say."""
    found = [(len(extension), form) for form, extensions in FORMATS.items() for extension in extensions
             if str(name).lower().endswith(extension)]
    return max(found)[1] if found else None


def looks_like(text: str) -> str:
    """The form a text is in, by how it starts."""
    if looks_like_hop(text):
        return HOP
    if not text.lstrip().startswith("{"):
        return COMPOSE
    if is_graph(text):
        return GRAPH
    return STACK if any(f'"{key}"' in text for key in spec.DESIGNED) else JSON


# -- reading -------------------------------------------------------------------------------------------

@dataclass
class Read:
    """A stack that has been read, and what's to be said of it."""
    stack: Stack
    form: str
    text: str
    said: list[Mistake] = field(default_factory=list)       # problems, warnings, notes
    looked: bool = False            # whether there was a place to look for its env files

    @property
    def has_problems(self) -> bool:
        return any(mistake.level in ("error", "problem") for mistake in self.said)


def read(text: str, file: str = "", folder: Path | None = None, env_file: Path | None = None,
         find_processor: Callable[[str], str | None] | None = None, more: Mapping[str, str] | None = None) -> Read:
    """A stack from a text, in the form its file's name says or else that it looks like. folder is where its env
    files are; env_file is one to read instead of them, and more is what
    the last of them is about to have too. Raises HopError, ComposeError, ContractError or FormatError."""
    form, looked = format_of(file) or looks_like(text), folder is not None or env_file is not None
    if form in (STACK, JSON) and is_graph(text):
        form = GRAPH
    if form in ONLY_WRITTEN:
        raise FormatError(ONLY_WRITTEN[form])
    if form == HOP:
        compiled = compile_hop(text, find_processor)
        stack = Stack.of(compiled.design, folder, env_file)
        if more:
            stack = replace(stack, env=stack.env.about_to_have(more, env_files_in(stack.design)[-1]))
        if looked and stack.missing():              # with nowhere to look, nobody can tell
            raise HopError([undefined(name, compiled.names.variables.get(name), stack) for name in stack.missing()])
        return Read(stack, form, text, compiled.wrong(stack.env.all_values()), looked)
    said, mounts = [], []
    if form == COMPOSE:
        found = yaml.read(text)
        stack, said = Stack.of(found.design, folder, env_file), found.said
        mounts = yaml.mount_problems(found, stack.env.all_values())
    elif form == GRAPH:
        found = graph.read(text)
        designed = graph.to_design(found)
        design.write(designed)                                  # raises for one that isn't a stack
        stack = Stack.of(designed, folder, env_file)
        graph.check(found, stack.env.all_values())
    else:
        designed = design.read(text) if form == STACK else as_designed(design_in_json(text))
        stack = Stack.of(designed, folder, env_file)
    said += [Mistake(problem.level, problem.message) for problem in [*mounts, *stack.problems()]]
    return Read(stack, form, text, said, looked)


def undefined(name: str, variable: Variable | None, stack: Stack) -> Mistake:
    """A variable that's used, or said to exist, and has no value anywhere: compose couldn't take the file. variable
    is None for one that's inside an address (https://${HOST}/...)."""
    files = env_files_in(stack.design)
    gone = [file for file in files if file not in stack.env.files]
    where = "the env file" if stack.env.instead is not None else " or ".join(files)
    why = f" ({' and '.join(gone)} {'isn' if len(gone) == 1 else 'aren'}'t there)" if gone and stack.env.instead is None else ""
    message = f"<{name}> has no value: it isn't in {where}{why}, and has no default here (var <{name}> = ...)"
    if variable is None:
        return Mistake("error", message)
    if not variable.declared:
        message += ". A short name needs it: it's the address of the organization the repository is in"
    return Mistake("error", message, variable.line, variable.column)


def design_in_json(text: str) -> Design:
    spec.read(text)                     # raises for a .stack, by name
    return design.read(text)


def is_graph(text: str) -> bool:
    try:
        content = json.loads(text)
    except ValueError:
        return False                    # the spec's reader says what's wrong with it
    return isinstance(content, dict) and "graph" in content


# -- writing -------------------------------------------------------------------------------------------

def write(found: Read, form: str, onto: str | None = None, setup: Setup = DEFAULT_SETUP, web_ui: bool = False,
          made_from: str = "") -> tuple[str, list[Mistake]]:
    """The stack in a form, and what there is to say of that. onto is the text of the file that's there: a compose
    file is written into, and a .hop's names are kept. Raises FormatError, ContractError or ComposeError."""
    refused = [mistake.message for mistake in found.said if mistake.level == "error"]
    if refused and form in (STACK, HOP, JSON, GRAPH):
        raise FormatError(refused[0] + (f" (and {len(refused) - 1} more)" if refused[1:] else ""))
    stack = found.stack
    if form == COMPOSE:
        if found.form == COMPOSE and onto is None and not web_ui:
            return found.text, []
        said = to_be_deployed(stack) if found.looked else []
        if onto is not None:
            stack, more = changed_in(stack, found.form, onto)
            said += more
        return stack.to_yaml(onto=onto, setup=setup, web_ui=web_ui, made_from=made_from), said
    if form == HOP:
        return hop_onto(stack, onto, made_from), left_to_the_env_file(stack)
    if form == JSON:
        return stack.to_json(), left_out_of_json(stack)
    return {STACK: stack.to_stack, GRAPH: stack.to_graph, MERMAID: stack.to_mermaid}[form](), []


def changed_in(stack: Stack, form: str, text: str) -> tuple[Stack, list[Mistake]]:
    """The stack in a compose file with what was changed in this form of it. A .stack has a place for all of it."""
    if form not in HOLDS_LESS:
        return stack, []
    there = replace(stack, design=yaml.read(text).design)
    was = as_a_hop_says(there.design) if form == HOP else as_a_json_says(there)
    merged, said = merge(there.design, was, stack.design, stack.env.all_values())
    return replace(stack, design=merged), said


def as_a_hop_says(stack: Design) -> Design:
    """A stack as its .hop has it: printed, and compiled. One whose .hop doesn't compile is taken as it is."""
    try:
        return compile_hop(print_hop(stack)).design
    except HopError:
        return stack


def as_a_json_says(stack: Stack) -> Design:
    try:
        return as_designed(design.read(stack.to_json()))
    except ContractError:
        return stack.design


def hop_onto(stack: Stack, text: str | None, made_from: str) -> str:
    """The stack as a .hop: the one that's there when it says that already, else a new one with its names."""
    if text is None:
        return stack.to_hop(file=made_from or None)
    try:
        there = compile_hop(text).design
    except HopError:
        return stack.to_hop(file=made_from or None)
    if design.write(there) == design.write(as_a_hop_says(stack.design)):
        return text
    return stack.to_hop(file=made_from or None, names=names_in(text))


# -- what there is to say ------------------------------------------------------------------------------

def to_be_deployed(stack: Stack) -> list[Mistake]:
    """What a compose file needs from its env files, and they don't give."""
    files = env_files_in(stack.design)
    gone = [file for file in files if stack.env.instead is None and file not in stack.env.files]
    said = [Mistake("warning", f"{file} isn't there yet: the hoppers read PUID and PGID from it, and compose needs it before deploying")
            for file in gone]
    organizations = (blueprint.PROCESSORS, blueprint.POSTPROCESSORS)
    return said + [Mistake("warning", f"{name} has no value: {' or '.join(files)} has to give it one before deploying"
                                      + (", the address of the organization they're in" if name in organizations else ""))
                   for name in stack.missing()]


def left_out_of_json(stack: Stack) -> list[Mistake]:
    """What the env files give the hoppers and nothing in the stack says: a processor's or a step's,
    or something of the file's own. Names, never values."""
    said, found = stack.to_stack(), {}
    for hopper in stack.design.hoppers:
        files = env_files_of(hopper.get("docker", {}))
        for name in stack.env.for_container(files):
            if name not in KNOWN and not name.startswith("HOPPER_") and f'"{name}"' not in said and f"${{{name}}}" not in said:
                found.setdefault(", ".join(files), {})[name] = None
    return [Mistake("note", f"the JSON leaves {', '.join(more)} to {file}") for file, more in found.items()]


def left_to_the_env_file(stack: Stack) -> list[Mistake]:
    """What hopper reads from a stack's env file (PUID, TZ, APPRISE_URLS ...) and the hoppers here
    say themselves: a .hop leaves it to the env file."""
    names = {name: None for hopper in stack.design.hoppers for name in hopper.get("environment", {})
             if name in KNOWN and name not in stack.env.for_container(env_files_of(hopper.get("docker", {})))}
    return [Mistake("note", f"{', '.join(names)}: a .hop leaves these to the stack's env file, so put them there")] if names else []
