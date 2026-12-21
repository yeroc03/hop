"""Formats: the forms a stack can be in, and going from one to another.

    hop        .hop                 the language (language/)             read, written
    compose    .yaml .yml           a compose file (translate)           read, written
    json       .json                hopper's own form (exchange)         read, written
    graph      .graph.json          how the hoppers join (drawing)       written
    mermaid    .mmd .mermaid        the same as a diagram (drawing)      written

Whatever is read becomes a compose file, the fullest of them, and every form is written from
that. Only JSON to JSON goes straight across. What a form has no room for is said, as a note:
nothing is left out quietly.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from hopper.spec import stack as spec

from .checks import check_stack
from .compose import ComposeFile
from .drawing import graph, mermaid
from .exchange import KNOWN, Env, ExchangeError, from_compose, to_compose
from .language import Mistake, compile_hop, looks_like_hop
from .language.checks import resolved_copy
from .language.printer import print_hop
from .templates import DEFAULT_SETUP, Setup
from .translate import read_stack

HOP, COMPOSE, JSON, GRAPH, MERMAID = "hop", "compose", "json", "graph", "mermaid"
FORMATS = {HOP: (".hop",), COMPOSE: (".yaml", ".yml"), JSON: (".json",), GRAPH: (".graph.json",),
           MERMAID: (".mmd", ".mermaid")}
READ = (HOP, COMPOSE, JSON)


def format_of(name: str | Path) -> str | None:
    """The form a file is in, by its extension (the longest that fits); None: it doesn't say."""
    found = [(len(extension), form) for form, extensions in FORMATS.items() for extension in extensions
             if str(name).lower().endswith(extension)]
    return max(found)[1] if found else None


def looks_like(text: str) -> str:
    """The form a text is in, by how it starts."""
    if looks_like_hop(text):
        return HOP
    return JSON if text.lstrip().startswith("{") else COMPOSE


@dataclass
class Read:
    """A stack that has been read, whatever it was in."""
    compose: str                        # as a compose file
    file: str                           # what it was read from, by name
    env: Env
    said: list[Mistake] = field(default_factory=list)       # problems, warnings, notes
    json: spec.Stack | None = None      # as it was, when it came as JSON

    @property
    def has_problems(self) -> bool:
        return any(mistake.level == "problem" for mistake in self.said)


def read(text: str, form: str, file: str, folder: Path | None = None, env_file: Path | None = None,
         setup: Setup = DEFAULT_SETUP) -> Read:
    """A stack from a text in one of the READ forms. folder is where its env files are looked for;
    env_file is one to read instead of them. setup is for what a new compose file has that the
    text doesn't say. Raises HopError, ComposeError, ContractError or ExchangeError."""
    if form == HOP:
        compiled = compile_hop(text, file, folder, setup=setup, env_file=env_file)
        return Read(compiled.text, file, _env(compiled.text, folder, env_file), list(compiled.mistakes))
    found = _stack_in(text) if form == JSON else None
    compose = to_compose(found, setup) if found else text
    env = _env(compose, folder, env_file)
    problems = check_stack(resolved_copy(read_stack(compose, file), env.all()))
    return Read(compose, file, env, [Mistake("problem", problem.message) for problem in problems], found)


def _stack_in(text: str) -> spec.Stack:
    try:
        content = json.loads(text)
    except ValueError:
        content = None                  # the spec's reader says what's wrong with it
    if isinstance(content, dict) and "graph" in content:
        raise ExchangeError("it's a graph, which only says how the hoppers join, not what they are")
    return spec.read(text)


def _env(compose: str, folder: Path | None, env_file: Path | None) -> Env:
    if env_file is not None:
        return Env.of_file(env_file)
    return Env.beside(folder, ComposeFile(compose)) if folder is not None else Env()


def write(found: Read, form: str) -> tuple[str, list[str]]:
    """The stack in a form, and what that form has no room for, in words."""
    if form == COMPOSE:
        return found.compose, []
    if form == JSON:
        stack, notes = (found.json, []) if found.json else from_compose(ComposeFile(found.compose), found.env)
        return spec.write(stack), notes
    stack = read_stack(found.compose, found.file)
    if form == HOP:
        compose = ComposeFile(found.compose)
        files = [name for service in compose.service_names() for name in compose.env_files(service)]
        return print_hop(stack, found.file, compose, files[0] if files else None), _left_to_the_env_file(
            compose, found.env)
    drawn = graph(stack, found.env.all())
    return (json.dumps(drawn, indent=2, ensure_ascii=False) + "\n" if form == GRAPH else mermaid(drawn)), []


def _left_to_the_env_file(compose: ComposeFile, env: Env) -> list[str]:
    """What hopper reads from a stack's env file (PUID, TZ, APPRISE_URLS ...) and this one's
    services say themselves: a .hop leaves it to the env file."""
    names = {name: None for service in compose.service_names() for name in compose.environment(service)
             if name in KNOWN and name not in env.gives(compose.env_files(service))}
    return [f"{', '.join(names)}: a .hop leaves these to the stack's env file, so put them there"] if names else []
