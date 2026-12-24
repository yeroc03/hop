"""The printer: a stack as .hop, the compiler's other direction.

The compose file stays the stack; this says it in hop, for hopper-yard's
hop tab and for `hop -t hop`. What it prints compiles back to the
same file (`tests/test_hop.py` compiles every example, prints it, and
compiles that), apart from what hop can't say, which it names in a comment
rather than leaving out quietly.

Names are made the same way every time, so a stack printed twice reads the
same:

    <MOVIES>             a compose variable a share's path starts with
    $movies              a share: its variable's name, else its folder's, lower case
    $movies_download     a folder in it: the share's name, then each part of the path
                         (templates left out), joined by _ (a second of a name: _2)
    @filebot             a processor from a repository or a folder: its name
    +calibre_add         a postprocessor: its name, - as _

Chain folders (.hopperstack/STACK/...) aren't named: they're the lines between
hoppers, `#a | #b` (series), `#split *.pdf | #pdfs` (a branch of a fan-out)
and `#tv 2| #anime` (what one sets aside, another's input). hopper's own
processors (@move, @all, @none) and steps (+delete, +cleanup ...) are never
declared. When a ComposeFile is given, each hopper's own settings are printed
in its parentheses: the preprocessor's as ^base(--max-files 25), first, the
rest as they are (CLEANUP_PATTERNS=...), last. Where hop has two spellings,
stack, env, > and | are the ones printed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import PurePosixPath

from hopper.spec import contract, folders
from hopper.spec.graph import UNPROCESSED, Edge, Graph

from .. import blueprint
from ..compose import ComposeFile
from ..model import Hopper, Stack
from . import preprocessor
from .build import as_typed
from .mistakes import HopError
from .tokens import tokens

VARIABLE = re.compile(r"^\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:(?P<how>:-|:\?)(?P<default>[^}]*))?\}")
NAMES_ONE = re.compile(r"(?<!\$)\$(?!\$)")    # a compose variable somewhere: a $ by itself, not $$
SPECIAL = re.compile(r"""[\s()>|,;"'#]""")
FOLLOWS = "{parent}/{name}"                 # move's destination for a folder with no template


def print_hop(stack: Stack, file: str | None = None, compose: ComposeFile | None = None,
              env: str | None = None) -> str:
    return Printer(stack, compose).run(file, env)


def quote(word: str) -> str:
    """A word as hop reads it back: in double quotes when it has to be."""
    if word and not SPECIAL.search(word) and word[0] not in "$@#+^<" and closed(word):
        return word
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"') + '"'


def closed(word: str) -> bool:
    """Whether every { and [ in a word closes, as hop reads it."""
    try:
        return bool(tokens(f"({word})"))
    except HopError:
        return False


UNNAMED = "stack"                 # a stack whose file has no name: (hop needs one)
SHORT_REF = re.compile(r"[A-Za-z0-9._+-]+")


def source_as_hop(source: str, variable: str) -> str:
    """A source as hop declares it: a short name (filebot:v1) for a repository in
    its organization, written through the variable (${PROCESSORS}/filebot.git@v1),
    which is what a short name compiles to; else the source itself, quoted."""
    last = source.rsplit("/", 1)[-1]
    address, ref = source.rsplit("@", 1) if "@" in last else (source, "")
    found = blueprint.organization_of(address)
    if found and found[0] == variable and (not ref or SHORT_REF.fullmatch(ref)):
        return found[1] + (f":{ref}" if ref else "")
    return quote(source)


def own_settings(environment: dict[str, str | None]) -> tuple[dict[str, str], list[str]]:
    """A hopper's own settings as hop says them (NAME=value in its parentheses):
    its environment but for hopper's settings and what the stack's env file
    gives every container, $$ read back as $. Those naming a compose variable, or
    of several lines, hop can't say; their names come second."""
    known = set(blueprint.SETTINGS) | {name for name, *_ in blueprint.CONTAINER_VARIABLES}
    said, unsaid = {}, []
    for name, value in environment.items():
        if name in known or value is None:
            continue
        if NAMES_ONE.search(value) or "\n" in value:
            unsaid.append(name)
        else:
            said[name] = as_typed(value)
    return said, unsaid


def workspace_by_hand(hopper: Hopper) -> bool:
    """Whether a hopper's workspace is somewhere hop wouldn't have put it, and has no way to say."""
    if hopper.workspace is None:
        return False
    return hopper.share is None or hopper.workspace != f"{hopper.share.path}/{blueprint.WORKSPACE_FOLDER}/{hopper.name}"


def slug(text: str) -> str:
    """A name in hop: lower case letters, digits and _."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_") or "x"


@dataclass
class Root:
    path: str                    # as written: ${MOVIES:-/volume2/movies}, or /volume2/movies
    name: str
    variable: str | None = None  # <MOVIES>


@dataclass
class Printer:
    stack: Stack
    compose: ComposeFile | None = None
    roots: list[Root] = field(default_factory=list)
    folders: dict[str, str] = field(default_factory=dict)            # path -> $name
    declared_folders: list[tuple[str, str]] = field(default_factory=list)   # ($name, value)
    taken: set[str] = field(default_factory=set)
    processors: dict[str, str] = field(default_factory=dict)         # source -> @name
    steps: dict[str, str] = field(default_factory=dict)              # source -> +name
    unsaid: list[str] = field(default_factory=list)

    def run(self, file: str | None, env: str | None) -> str:
        hoppers = [self.hopper(h) for h in self.stack.hoppers]
        graph = [line for h in self.stack.hoppers if not self.branch_taker(h) for line in self.lines(h)]
        out = [f"// {self.stack.name or 'stack'}, as hop" + (f": printed from {file}" if file else "")]
        out.append(f"stack {self.stack.name or UNNAMED}")
        if env:
            out.append(f"env   {env}")
        variables = [root for root in self.roots if root.variable]
        if variables:
            out.append("")
            for root in variables:
                match = VARIABLE.match(root.path)
                default = match["default"] if match["how"] == ":-" else None
                out.append(f"<{root.variable}>" + (f" = {quote(default)}" if default else ""))
        if self.roots or self.declared_folders:
            out += ["", "// folders"]
            out += [f"${root.name} = " + (f"<{root.variable}>" if root.variable else quote(root.path))
                    for root in self.roots]
            out += [f"${name} = {value}" for name, value in self.declared_folders]
        if self.processors or self.steps:
            out += ["", "// processors and postprocessors"]
            out += [f"@{name} = {source_as_hop(source, blueprint.PROCESSORS)}"
                    for source, name in self.processors.items()]
            out += [f"+{name} = {source_as_hop(source, blueprint.POSTPROCESSORS)}"
                    for source, name in self.steps.items()]
        out += ["", "// hoppers", *hoppers, "", "// graph", *graph]
        if self.unsaid:
            out += ["", "// not said in hop (the compose file has them):"]
            out += [f"//   {line}" for line in self.unsaid]
        return "\n".join(out) + "\n"

    @cached_property
    def graph(self) -> Graph:
        return self.stack.graph()

    # -- folders ---------------------------------------------------------------------------------

    def root_of(self, path: str) -> Root | None:
        for root in self.roots:
            if path == root.path or path.startswith(root.path + "/"):
                return root
        share = next((s for s in self.stack.shares() if path == str(s.path)
                      or path.startswith(str(s.path) + "/")), None)
        written = str(share.path) if share else None
        if written is None:
            match = VARIABLE.match(path)
            written = match.group(0) if match else None
        if written is None:
            return None
        match = VARIABLE.match(written)
        variable = match["name"] if match and match.group(0) == written else None
        name = self.unique(slug(variable or PurePosixPath(written).name))
        root = Root(written, name, variable)
        self.roots.append(root)
        return root

    def unique(self, name: str) -> str:
        found, n = name, 2
        while found in self.taken:
            found, n = f"{name}_{n}", n + 1
        self.taken.add(found)
        return found

    def folder(self, path: str, template: str | None = None) -> str | None:
        """A named folder's $name, declared the first time (None: not in any share)."""
        key = path + ("/" + template if template else "")
        if key in self.folders:
            return self.folders[key]
        root = self.root_of(path)
        if root is None:
            return None
        rest = path[len(root.path):].strip("/")
        inside = "/".join(part for part in (rest, template) if part)
        if not inside:
            self.folders[key] = f"${root.name}"
            return self.folders[key]
        plain = [part for part in rest.split("/") if part] if rest else []
        plain += [part for part in re.sub(r"\{[^}]*\}", "", template or "").split("/") if part]
        name = self.unique(slug("_".join([root.name, *plain])))
        self.declared_folders.append((name, f"${root.name}({quote(inside)})"))
        self.folders[key] = f"${name}"
        return self.folders[key]

    # -- a hopper's parentheses -----------------------------------------------------------------

    def hopper(self, hopper: Hopper) -> str:
        parts = [self.processor(hopper)]
        steps = self.read_steps(hopper)
        for step in steps:
            parts.append(self.step(hopper, step))
        if self.feeding(hopper) and not any(step.source.kind == contract.STANDARD
                                            and step.source.name == blueprint.DELETE_STEP for step in steps):
            self.unsaid.append(f"{hopper.name} keeps what it takes from its chain folder (no delete): "
                               "hop's | and 2| always delete")
        if workspace_by_hand(hopper):
            self.unsaid.append(f"{hopper.name}'s HOPPER_WORKSPACE, {hopper.workspace}")
        parameters, settings = preprocessor.written(self.settings(hopper))
        if parameters:
            parts.insert(0, self.call("^" + preprocessor.BASE, parameters))
        parts += [f"{name}={quote(value)}" for name, value in settings.items()]
        return f"#{hopper.name} = ({' '.join(parts)})"

    def processor(self, hopper: Hopper) -> str:
        command = hopper.command
        if command is None:
            self.unsaid.append(f"{hopper.name}'s HOPPER_PROCESS, which hopper can't read")
            return "@move"
        arguments = self.arguments(hopper, blueprint.PROCESS, command)
        if command.source.kind == contract.STANDARD:
            if command.written in contract.WHOLE:
                return f"@{command.written}"
            rules = self.move_rules(hopper) or []
            if rules and rules[-1].destination is None:     # globs placed as they arrived
                return self.call("@move", rules[-1].globs)
            return "@move"
        source = str(command.source)
        if source not in self.processors:
            self.processors[source] = self.unique_declared(slug(command.name), self.processors)
        return self.call(f"@{self.processors[source]}", arguments)

    def arguments(self, hopper: Hopper, setting: str, command: contract.Command) -> list[str]:
        """A command's arguments as the .hop has them. One naming a compose variable is printed as
        its text, which isn't what it means: hop can't say that."""
        for word in command.arguments:
            if NAMES_ONE.search(word):
                self.unsaid.append(f"{hopper.name}'s {setting} names a compose variable: {word}")
        return [as_typed(word) for word in command.arguments]

    def unique_declared(self, name: str, declared: dict[str, str]) -> str:
        found, n = name, 2
        while found in declared.values() or found in (contract.MOVE, *contract.WHOLE):
            found, n = f"{name}_{n}", n + 1
        return found

    def read_steps(self, hopper: Hopper) -> tuple[contract.Command, ...]:
        try:
            return blueprint.read_postprocess(hopper.postprocess)
        except contract.ContractError:
            self.unsaid.append(f"{hopper.name}'s HOPPER_POSTPROCESS, which hopper can't read")
            return ()

    def step(self, hopper: Hopper, step: contract.Command) -> str:
        arguments = self.arguments(hopper, blueprint.POSTPROCESS, step)
        if step.source.kind == contract.STANDARD:
            return self.call(f"+{step.name}", arguments)
        source = str(step.source)
        if source not in self.steps:
            self.steps[source] = self.unique_declared(slug(step.name), self.steps)
        return self.call(f"+{self.steps[source]}", arguments)

    @staticmethod
    def call(name: str, arguments) -> str:
        return f"{name}({' '.join(quote(a) for a in arguments)})" if arguments else name

    def settings(self, hopper: Hopper) -> dict[str, str]:
        if self.compose is None or not hopper.service:
            return {}
        said, unsaid = own_settings(self.compose.environment(hopper.service))
        self.unsaid += [f"{hopper.name}'s {name}, which names a compose variable or has several lines"
                        for name in unsaid]
        return said

    # -- the graph -------------------------------------------------------------------------------

    def is_chain(self, path: PurePosixPath | None) -> bool:
        """Whether a folder is one between hoppers, or the stack's own, which holds them."""
        return path is not None and folders.chain(str(path)) is not None

    def feeding(self, hopper: Hopper) -> list[Edge]:
        """What feeds a hopper through its chain folder: the lines into it."""
        return self.graph.feeding(hopper.label) if self.is_chain(hopper.input_folder) else []

    def branch_taker(self, hopper: Hopper) -> bool:
        """Whether a hopper takes a branch of a move's fan-out: its line is printed after
        its feeder's, in the order of the feeder's rules."""
        lines = self.feeding(hopper)
        return bool(lines and lines[0].within and self.branch_globs(lines[0].feeder, hopper.name) is not None)

    def lines(self, hopper: Hopper) -> list[str]:
        name = f"#{hopper.name}"
        fed_by = self.feeding(hopper)
        if hopper.input is None:
            head = name
        elif not self.is_chain(hopper.input_folder):
            given = self.folder(hopper.input)
            head = f"{given} > {name}" if given else name
            if given is None:
                self.unsaid.append(f"{hopper.name}'s input, {hopper.input}, in no share")
        elif not fed_by:
            self.unsaid.append(f"{hopper.name}'s input, a chain folder nothing fills")
            head = name
        else:
            edge = fed_by[0]
            if edge.kind == UNPROCESSED:
                head = f"#{edge.feeder} 2| {name}"
            else:
                globs = (self.branch_globs(edge.feeder, hopper.name) or []) if edge.within else []
                head = " ".join([f"#{edge.feeder}", *(quote(g) for g in globs), "|", name])
            for other in fed_by[1:]:
                self.unsaid.append(f"#{other.feeder} feeds {hopper.name} too: hop names a folder for several "
                                   "hoppers to fill")

        line, rules = head, self.rules(hopper)
        output = hopper.output_folder
        template = rules.pop("output template", None)
        if output is not None and not self.is_chain(output) and (hopper.output or template):
            given = self.folder(str(output), template)
            if given:
                line += f" > {given}"
            else:
                self.unsaid.append(f"{hopper.name}'s output, {output}, in no share")
        aside = hopper.unprocessed_folder
        if hopper.unprocessed and aside is not None and not self.is_chain(aside):
            given = self.folder(str(aside))
            if given:
                line += f" 2> {given}"
            else:
                self.unsaid.append(f"{hopper.name}'s unprocessed folder, {aside}, in no share")
        return [line, *rules.get("lines", [])]

    def move_rules(self, hopper: Hopper) -> list[blueprint.Rule] | None:
        command = hopper.command
        if command is None or command.source.kind != contract.STANDARD or command.written in contract.WHOLE:
            return None
        return blueprint.move_rules([as_typed(word) for word in command.arguments])

    def branch_globs(self, feeder_name: str, branch: str) -> list[str] | None:
        feeder = self.stack.hopper(feeder_name)
        for rule in (self.move_rules(feeder) or []) if feeder else []:
            if rule.destination == f"{branch}/{FOLLOWS}":
                return rule.globs
        return None

    def rules(self, hopper: Hopper) -> dict:
        """move's rules as graph lines: a rule into a branch is its taker's line; a rule
        into a folder in the output, `#h GLOBS > $folder`; one rule with no globs, the
        output's template. A last rule with no destination stays move's own argument,
        @move(GLOBS) (processor)."""
        rules = self.move_rules(hopper)
        if rules and rules[-1].destination is None:
            rules = rules[:-1]
        if not rules:
            return {}
        takers = {h.name: h for h in self.stack.hoppers
                  if any(edge.feeder == hopper.label and edge.within for edge in self.feeding(h))}
        if len(rules) == 1 and not rules[0].globs and rules[0].destination:
            return {"output template": rules[0].destination}
        found = []
        printed = set()                     # the takers whose own line, with their first globs, is there
        output = hopper.output_folder
        for rule in rules:
            destination = rule.destination or FOLLOWS
            branch = destination.split("/", 1)[0]
            globs = " ".join(quote(g) for g in rule.globs) or "*"
            if branch in takers and destination == f"{branch}/{FOLLOWS}":
                if branch in printed:
                    found.append(f"#{hopper.name} {globs} | #{branch}")
                elif self.feeding(takers[branch])[0].feeder == hopper.label:
                    found += self.lines(takers[branch])     # its taker's line, in the rules' order
                    printed.add(branch)
                continue
            if self.is_chain(output):
                self.unsaid.append(f"{hopper.name}'s rule {' '.join(rule.globs) or '*'} -> {destination}, "
                                   "into a chain folder: hop says that only for a branch")
                continue
            if destination == FOLLOWS:
                folder, template = str(output), None
            elif destination.endswith("/" + FOLLOWS):
                folder, template = f"{output}/{destination[:-len(FOLLOWS) - 1]}", None
            else:
                folder, template = str(output), destination
            given = self.folder(folder, template) if output is not None else None
            if given is None:
                why = "in no share" if output is not None else "without an input to go from"
                self.unsaid.append(f"{hopper.name}'s rule {globs} -> {destination}, {why}")
                continue
            found.append(f"#{hopper.name} {globs} > {given}")
        return {"lines": found}
