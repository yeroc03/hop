"""Formats: the forms a stack can be in, and going from one to another.

    hop        .hop                 the language (language/)             read, written
    compose    .yaml .yml           a compose file (translate)           read, written
    json       .json                hopper's own form (exchange)         read, written
    stack      .stack               the same, as it was designed         read, written
    graph      .graph               its graph (hopper.spec.graph)        written
    mermaid    .mmd .mermaid        the same as a diagram (drawing)      written

The .stack is to be what every form is read into and written from (stack.Stack). So far that's a
.hop's and a .json's way in, and the way out of a .json, a .graph and a diagram. A compose file and
a .hop are still written from a compose file, which is what every form was made into before. What a
form has no room for is said, as a note: nothing is left out quietly.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from hopper.spec import design, graph
from hopper.spec import resolved as spec

from . import rules
from .checks import check_stack
from .compose import ComposeFile
from .drawing import mermaid, of_compose
from .env import KNOWN, Env
from .exchange import ExchangeError, from_compose, to_compose
from .language import Mistake, compile_hop, looks_like_hop
from .language.checks import resolved_copy
from .language.printer import print_hop
from .stack import Stack, env_file_of
from .templates import DEFAULT_SETUP, Setup
from .translate import read_stack

HOP, COMPOSE, JSON, STACK, GRAPH, MERMAID = "hop", "compose", "json", "stack", "graph", "mermaid"
FORMATS = {HOP: (".hop",), COMPOSE: (".yaml", ".yml"), JSON: (".json",), STACK: (".stack",), GRAPH: (".graph",),
           MERMAID: (".mmd", ".mermaid")}
READ = (HOP, COMPOSE, JSON, STACK)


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
    return STACK if any(f'"{key}"' in text for key in spec.DESIGNED) else JSON


@dataclass
class Read:
    """A stack that has been read, whatever it was in."""
    file: str                           # what it was read from, by name
    env: Env
    compose: str | None = None          # as a compose file
    stack: Stack | None = None          # as a .stack
    said: list[Mistake] = field(default_factory=list)       # problems, warnings, notes
    json: spec.Resolved | None = None      # as it was, when it came as JSON

    @property
    def has_problems(self) -> bool:
        return any(mistake.level == "problem" for mistake in self.said)


def read(text: str, form: str, file: str, folder: Path | None = None, env_file: Path | None = None,
         setup: Setup = DEFAULT_SETUP, needs_values: bool = True) -> Read:
    """A stack from a text in one of the READ forms. folder is where its env files are looked for;
    env_file is one to read instead of them. setup is for what a new compose file has that the
    text doesn't say. needs_values is whether it's to be written with its variables' values.
    Raises HopError, ComposeError, ContractError or ExchangeError."""
    if form == MERMAID:
        raise ExchangeError("a diagram is only written: it's made from a .stack")
    if form == GRAPH or form in (STACK, JSON) and is_graph(text):
        raise ExchangeError("a .graph is only written: it's made from a .stack, which says the same in fewer words")
    if form == STACK:
        stack = Stack.read(text, folder, env_file)
        return Read(file, stack.env, stack=stack, said=wrong_with(stack))
    if form == HOP:
        compiled = compile_hop(text, file, folder, setup=setup, env_file=env_file, needs_values=needs_values)
        env = _env(compiled.text, folder, env_file)
        return Read(file, env, compiled.text, Stack(compiled.design, env), list(compiled.mistakes))
    if form == JSON:
        found = spec.read(text)
        compose = to_compose(found, setup)
        stack = Stack(design.read(text), _env(compose, folder, env_file))
        return Read(file, stack.env, compose, stack, wrong_with(stack), found)
    env = _env(text, folder, env_file)
    problems = check_stack(resolved_copy(read_stack(text, file), env.all()))
    return Read(file, env, text, said=[Mistake("problem", problem.message) for problem in problems])


def wrong_with(stack: Stack) -> list[Mistake]:
    return [Mistake(problem.level, problem.message) for problem in rules.check(stack.design, stack.env.all())]


def is_graph(text: str) -> bool:
    try:
        content = json.loads(text)
    except ValueError:
        return False                    # the spec's reader says what's wrong with it
    return isinstance(content, dict) and "graph" in content


def _env(compose: str, folder: Path | None, env_file: Path | None) -> Env:
    if env_file is not None:
        return Env.of_file(env_file)
    if folder is None:
        return Env()
    file = ComposeFile(compose)
    return Env.beside(folder, [name for service in file.service_names() for name in file.env_files(service)])


def write(found: Read, form: str) -> tuple[str, list[str]]:
    """The stack in a form, and what that form has no room for, in words."""
    if form == STACK:
        if found.stack is None:
            raise ExchangeError("a .stack can't be made of a compose file yet, only of a .hop or a .json")
        return found.stack.to_stack(), []
    if form == JSON and found.json is None and found.stack is not None:
        return found.stack.to_json(), _left_out_of_json(found.stack)
    if form == MERMAID:
        return mermaid(_graph_of(found) if found.stack else of_compose(read_stack(found.compose, found.file), found.env.all())), []
    if form == GRAPH:
        return graph.write(_graph_of(found)), []
    if found.compose is None:
        raise ExchangeError("a .stack can't be made into a compose file or a .hop yet, only into a .json, a .graph "
                            "or a diagram")
    if form == COMPOSE:
        return found.compose, []
    if form == JSON:
        stack, notes = (found.json, []) if found.json else from_compose(ComposeFile(found.compose), found.env)
        return spec.write(stack), notes
    compose = ComposeFile(found.compose)
    files = [name for service in compose.service_names() for name in compose.env_files(service)]
    return print_hop(read_stack(found.compose, found.file), found.file, compose, files[0] if files else None), \
        _left_to_the_env_file(compose, found.env)


def _graph_of(found: Read) -> graph.Graph:
    """The stack's graph. A compose file's is its JSON's, until one is read into a .stack."""
    designed = found.stack.design if found.stack else \
        design.read(spec.write(from_compose(ComposeFile(found.compose or ""), found.env)[0]))
    return graph.to_graph(designed, found.env.all())


def _left_out_of_json(stack: Stack) -> list[str]:
    """What the env files give the hoppers and nothing in the stack says: a processor's or a step's,
    or something of the file's own. Names, never values."""
    files = list(dict.fromkeys(env_file_of(hopper.get("docker", {})) for hopper in stack.design.hoppers))
    said = stack.to_stack()
    names = [name for name in stack.env.gives(files)
             if name not in KNOWN and not name.startswith("HOPPER_") and f'"{name}"' not in said and f"${{{name}}}" not in said]
    return [f"the JSON leaves {', '.join(names)} to {', '.join(files)}"] if names else []


def _left_to_the_env_file(compose: ComposeFile, env: Env) -> list[str]:
    """What hopper reads from a stack's env file (PUID, TZ, APPRISE_URLS ...) and this one's
    services say themselves: a .hop leaves it to the env file."""
    names = {name: None for service in compose.service_names() for name in compose.environment(service)
             if name in KNOWN and name not in env.gives(compose.env_files(service))}
    return [f"{', '.join(names)}: a .hop leaves these to the stack's env file, so put them there"] if names else []
