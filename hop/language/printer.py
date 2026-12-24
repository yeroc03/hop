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
from hopper.spec.old_graph import UNPROCESSED, Edge, Graph

from .. import blueprint, variables
from ..compose import ComposeFile
from ..model import Hopper, Stack
from ..variables import as_typed
from . import preprocessor
from .mistakes import HopError
from .parse import SETTING
from .tokens import tokens

VARIABLE = re.compile(r"^\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:(?P<how>:-|:\?)(?P<default>[^}]*))?\}")
SPECIAL = re.compile(r"""[\s()>|,;"'#]""")
FOLLOWS = "{parent}/{name}"                 # move's destination for a folder with no template
OWN = (contract.MOVE, *contract.WHOLE)      # hopper's own processors, whose names are taken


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
    gives every container, $$ read back as $. Those naming a compose variable, of
    several lines, or with a name hop doesn't take (foo.bar) it can't say; their names come second."""
    known = set(blueprint.SETTINGS) | {name for name, *_ in blueprint.CONTAINER_VARIABLES}
    said, unsaid = {}, []
    for name, value in environment.items():
        if name in known or value is None:
            continue
        if variables.names(value) or "\n" in value or not SETTING.fullmatch(f"{name}="):
            unsaid.append(name)
        else:
            said[name] = as_typed(value)
    return said, unsaid


def workspace_by_hand(hopper: Hopper) -> bool:
    """Whether a hopper's workspace is somewhere hop wouldn't have put it, and has no way to say."""
    if hopper.workspace is None:
        return False
    return hopper.workspace not in (f"{share.path}/{blueprint.WORKSPACE_FOLDER}/{hopper.name}"
                                    for share in (hopper.share, hopper.share_of(hopper.output_folder)) if share)


def slug(text: str) -> str:
    """A name in hop: lower case letters, digits and _."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_") or "x"


def free_name(name: str, taken: set[str]) -> str:
    """The name, or name_2, name_3 ... when it's taken."""
    found, n = name, 2
    while found in taken:
        found, n = f"{name}_{n}", n + 1
    return found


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
    named: dict[str, str] = field(default_factory=dict)              # a folder's path -> $name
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
            out.append(f"env   {quote(env)}")
        given = [root for root in self.roots if root.variable]
        if given:
            out.append("")
            for root in given:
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
        """A folder's name, taken from now on."""
        found = free_name(name, self.taken)
        self.taken.add(found)
        return found

    def folder(self, path: str, template: str | None = None) -> str | None:
        """A named folder's $name, declared the first time (None: not in any share)."""
        key = path + ("/" + template if template else "")
        if key in self.named:
            return self.named[key]
        root = self.root_of(path)
        if root is None:
            return None
        rest = path[len(root.path):].strip("/")
        inside = "/".join(part for part in (rest, template) if part)
        if not inside:
            self.named[key] = f"${root.name}"
            return self.named[key]
        plain = [part for part in rest.split("/") if part] if rest else []
        plain += [part for part in re.sub(r"\{[^}]*\}", "", template or "").split("/") if part]
        name = self.unique(slug("_".join([root.name, *plain])))
        self.declared_folders.append((name, f"${root.name}({quote(inside)})"))
        self.named[key] = f"${name}"
        return self.named[key]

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
            rules = self.move_rules(hopper)
            if rules and rules[-1].destination is None:     # globs placed as they arrived
                return self.call("@move", rules[-1].globs)
            return "@move"
        source = str(command.source)
        if source not in self.processors:
            self.processors[source] = free_name(slug(command.name), {*self.processors.values(), *OWN})
        return self.call(f"@{self.processors[source]}", arguments)

    def arguments(self, hopper: Hopper, setting: str, command: contract.Command) -> list[str]:
        """A command's arguments as the .hop has them. One naming a compose variable is printed as
        its text, which isn't what it means: hop can't say that."""
        for word in command.arguments:
            if variables.names(word):
                self.unsaid.append(f"{hopper.name}'s {setting} names a compose variable: {word}")
        return [as_typed(word) for word in command.arguments]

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
            self.steps[source] = free_name(slug(step.name), {*self.steps.values(), *OWN})
        return self.call(f"+{self.steps[source]}", arguments)

    @staticmethod
    def call(name: str, arguments) -> str:
        return f"{name}({' '.join(quote(a) for a in arguments)})" if arguments else name

    def settings(self, hopper: Hopper) -> dict[str, str]:
        if self.compose is None or not hopper.service:
            return {}
        said, unsaid = own_settings(self.compose.environment(hopper.service))
        self.unsaid += [f"{hopper.name}'s {name}, which hop can't write"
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
        """A hopper's lines in the graph: its own, then one for each of its rules. The rules are read
        before its output, though they're printed after it: a folder is declared, and gets its name,
        the first time it's met."""
        line = self.fed(hopper)
        template = self.output_template(hopper)
        rules = [] if template else self.rule_lines(hopper)
        output, aside = hopper.output_folder, hopper.unprocessed_folder
        if output is not None and not self.is_chain(output) and (hopper.output or template):
            line += self.redirection(">", output, f"{hopper.name}'s output", template)
        if hopper.unprocessed and aside is not None and not self.is_chain(aside):
            line += self.redirection("2>", aside, f"{hopper.name}'s unprocessed folder")
        return [line, *rules]

    def fed(self, hopper: Hopper) -> str:
        """How a hopper's line starts: the folder it watches, or the hopper that feeds it."""
        name = f"#{hopper.name}"
        if hopper.input is None:
            return name
        if not self.is_chain(hopper.input_folder):
            given = self.folder(hopper.input)
            if given is None:
                self.unsaid.append(f"{hopper.name}'s input, {hopper.input}, in no share")
                return name
            return f"{given} > {name}"
        if not self.feeding(hopper):
            self.unsaid.append(f"{hopper.name}'s input, a chain folder nothing fills")
            return name
        first, *others = self.feeding(hopper)
        for other in others:
            self.unsaid.append(f"#{other.feeder} feeds {hopper.name} too: hop names a folder for several "
                               "hoppers to fill")
        if first.kind == UNPROCESSED:
            return f"#{first.feeder} 2| {name}"
        globs = (self.branch_globs(first.feeder, hopper.name) or []) if first.within else []
        return " ".join([f"#{first.feeder}", *(quote(g) for g in globs), "|", name])

    def redirection(self, sign: str, folder: PurePosixPath, what: str, template: str | None = None) -> str:
        """The sign and the $folder after it; nothing, and a note, for a folder in no share."""
        given = self.folder(str(folder), template)
        if given is None:
            self.unsaid.append(f"{what}, {folder}, in no share")
            return ""
        return f" {sign} {given}"

    # -- move's rules, as graph lines --------------------------------------------------------------

    def move_rules(self, hopper: Hopper) -> list[blueprint.Rule]:
        """The rules of a hopper that runs move; none for any other."""
        command = hopper.command
        if command is None or command.source.kind != contract.STANDARD or command.written in contract.WHOLE:
            return []
        return blueprint.move_rules([as_typed(word) for word in command.arguments])

    def placing_rules(self, hopper: Hopper) -> list[blueprint.Rule]:
        """The rules that say where files go. A last one that doesn't is printed as move's own
        argument, @move(GLOBS) (processor)."""
        rules = self.move_rules(hopper)
        return rules[:-1] if rules and rules[-1].destination is None else rules

    def output_template(self, hopper: Hopper) -> str | None:
        """The fields every file is placed by, when one rule without globs says it for all of them:
        they're printed as the output's own."""
        rules = self.placing_rules(hopper)
        if len(rules) == 1 and not rules[0].globs:
            return rules[0].destination
        return None

    def rule_lines(self, hopper: Hopper) -> list[str]:
        """A line for each rule, in their order. One into a branch is its taker's own line; any more
        into the same branch are `#h GLOBS | #taker`."""
        takers = {h.name: h for h in self.stack.hoppers
                  if any(edge.feeder == hopper.label and edge.within for edge in self.feeding(h))}
        found = []
        printed = set()                     # the takers whose own line is there
        for rule in self.placing_rules(hopper):
            destination = rule.destination or FOLLOWS
            globs = " ".join(quote(g) for g in rule.globs) or "*"
            branch = destination.split("/", 1)[0]
            if branch not in takers or destination != f"{branch}/{FOLLOWS}":
                found += self.folder_line(hopper, globs, destination)
            elif branch in printed:
                found.append(f"#{hopper.name} {globs} | #{branch}")
            elif self.feeding(takers[branch])[0].feeder == hopper.label:
                found += self.lines(takers[branch])
                printed.add(branch)
        return found

    def folder_line(self, hopper: Hopper, globs: str, destination: str) -> list[str]:
        """`#h GLOBS > $folder`, for a rule into a folder in the output; none, and a note, when hop
        can't say it."""
        output = hopper.output_folder
        rule = f"{hopper.name}'s rule {globs} -> {destination}"
        if output is None:
            self.unsaid.append(f"{rule}, without an input to go from")
            return []
        if self.is_chain(output):
            self.unsaid.append(f"{rule}, into a chain folder: hop says that only for a branch")
            return []
        if destination == FOLLOWS:
            given = self.folder(str(output))
        elif destination.endswith(f"/{FOLLOWS}"):
            given = self.folder(f"{output}/{destination.removesuffix(f'/{FOLLOWS}')}")
        else:
            given = self.folder(str(output), destination)
        if given is None:
            self.unsaid.append(f"{rule}, in no share")
            return []
        return [f"#{hopper.name} {globs} > {given}"]

    def branch_globs(self, feeder_name: str, branch: str) -> list[str] | None:
        """The globs of the first rule into a branch (None: there's no rule into it)."""
        feeder = self.stack.hopper(feeder_name)
        for rule in self.move_rules(feeder) if feeder else []:
            if rule.destination == f"{branch}/{FOLLOWS}":
                return rule.globs
        return None
