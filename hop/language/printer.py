"""The printer: a .stack as .hop, the compiler's other direction.

What it prints compiles back to the same .stack (`tests/test_hop.py` does it with every example), apart
from what hop can't say, which it names in a comment rather than leaving out quietly.

Names are made the same way every time, so a stack printed twice reads the same:

    var <MOVIES>         a variable, with its default
    $movies              a share: its variable's name, else its folder's, lower case
    $movies_download     a folder in it: the share's name, then each part of the path
                         (templates left out), joined by _ (a second of a name: _2)
    @filebot             a processor from a repository or a folder: its name
    +calibre_add         a postprocessor: its name, - as _

Given a .hop that says something like it already, its own names are used instead (``names_in``), for the folders,
processors and steps it has names for.

Chain folders (.hopperstack/STACK/...) aren't named: they're the lines between
hoppers, `#a | #b` (series), `#split *.pdf | #pdfs` (a branch of a fan-out)
and `#tv 2| #anime` (what one sets aside, another's input). hopper's own
processors (@move, @all, @none) and steps (+delete, +cleanup ...) are never
declared. Each hopper's own settings are in its parentheses: the preprocessor's as ^base(--max-files 25), first, the
rest as they are (CLEANUP_PATTERNS=...), last. Where hop has two spellings,
stack, env, > and | are the ones printed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Iterable, Mapping

from hopper.spec import contract, design, folders, graph
from hopper.spec.design import Design
from hopper.spec.graph import OUTPUT, UNPROCESSED

from .. import blueprint
from ..mounts import mounts, places, share_of
from ..variables import by_name
from ..yaml import variables_of
from . import preprocessor
from .facts import gather
from .mistakes import HopError
from .names import resolve, with_version
from .parse import SETTING, parse
from .tokens import tokens

Item = Mapping[str, Any]
SPECIAL = re.compile(r"""[\s()>|,;"'#]""")
FOLLOWS = "{parent}/{name}"                 # move's destination for a folder with no template
OWN = (contract.MOVE, *contract.WHOLE)      # hopper's own processors, whose names are taken
UNNAMED = "stack"                           # a stack that has no name: hop needs one
SHORT_REF = re.compile(r"[A-Za-z0-9._+-]+")
CONTAINER = [name for name, *_ in blueprint.CONTAINER_VARIABLES]        # left to the stack's env file
STARTED_BY = ("image", "data", "env_file", "container_name")            # how a container is started: never hop's to say


@dataclass
class Named:
    """The names to use: a folder's by its path (and its template), a processor's and a step's by its source."""
    folders: dict[str, str] = field(default_factory=dict)
    processors: dict[str, str] = field(default_factory=dict)
    steps: dict[str, str] = field(default_factory=dict)


def print_hop(stack: Design, file: str | None = None, names: Named = Named(), unsaid: Iterable[str] = ()) -> str:
    """The stack as hop. unsaid is what couldn't even be put in the stack, to be named with the rest at the end."""
    return Printer(stack, names, unsaid=list(unsaid)).run(file)


def names_in(text: str) -> Named:
    """The names a .hop has. None of them when it can't be read."""
    try:
        program = parse(tokens(text))
        names = resolve(program)
        gather(program, names)
    except HopError:
        return Named()
    found = Named()
    for folder in names.folders.values():
        found.folders.setdefault(by_name(folder.path) + (f"/{folder.template}" if folder.template else ""), folder.name)
    for processor in names.processors.values():
        if processor.source and not processor.arguments:        # one with arguments is more than its source
            found.processors.setdefault(by_name(processor.source), processor.name)
    for name, words in names.steps.items():
        if len(words) == 1 and "/" in words[0]:
            found.steps.setdefault(by_name(words[0]), name)
    return found


def quote(word: str) -> str:
    """A word as hop reads it back: in double quotes when it has to be."""
    if word and not SPECIAL.search(word) and word[0] not in "$@#+^<" and closed(word):
        return word
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"') + '"'


def doubled(folder: str) -> str:
    """A folder as hop has it, two dollars for one: a single one would be a variable of compose's."""
    return folder.replace("$", "$$")


def closed(word: str) -> bool:
    """Whether every { and [ in a word closes, as hop reads it."""
    try:
        return bool(tokens(f"({word})"))
    except HopError:
        return False


def source_as_hop(source: str, variable: str) -> str:
    """A source as hop declares it: a short name (filebot:v1) for a repository in
    its organization, written through the variable (${PROCESSORS}/filebot.git@v1),
    which is what a short name compiles to; else its address, its version after a
    colon too (https://.../filebot.git:v1), or its folder, quoted."""
    last = source.rsplit("/", 1)[-1]
    address, ref = source.rsplit("@", 1) if "@" in last else (source, "")
    found = blueprint.organization_of(address)
    if found and found[0] == variable and (not ref or SHORT_REF.fullmatch(ref)):
        return found[1] + (f":{ref}" if ref else "")
    versioned = f"{address}:{ref}"
    return quote(versioned if ref and with_version(versioned) == source else source)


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
class Printer:
    stack: Design
    names: Named = field(default_factory=Named)
    roots: dict[str, str] = field(default_factory=dict)             # a share's path -> its name
    named: dict[str, str] = field(default_factory=dict)             # a folder's path -> $name
    declared_folders: list[tuple[str, str]] = field(default_factory=list)   # ($name, value)
    taken: set[str] = field(default_factory=set)
    processors: dict[str, str] = field(default_factory=dict)        # source -> @name
    steps: dict[str, str] = field(default_factory=dict)             # source -> +name
    unsaid: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.graph = graph.to_graph(self.stack)
        self.items = {item["name"]: item for item in self.stack.hoppers}
        known = self.stack.variables
        self.shares = [share for item in self.stack.hoppers for share in mounts(item, known)]
        self.taken |= {*self.names.folders.values()}

    def run(self, file: str | None) -> str:
        hoppers = [self.hopper(item) for item in self.stack.hoppers]
        lines = [line for item in self.stack.hoppers if not self.branch_taker(item) for line in self.lines(item)]
        for loose in self.stack.unattached_folders:
            self.folder(loose)
        out = [f"// {self.stack.name or 'stack'}, as hop" + (f": printed from {file}" if file else "")]
        out.append(f"stack {self.stack.name or UNNAMED}")
        files = self.env_files()
        if files:
            out.append(f"env   {' '.join(map(quote, files))}")
        folders_ = [f"${name} = " + (f"<{path[2:-1]}>" if design.VARIABLE.fullmatch(path) else quote(doubled(path))) for path, name in self.roots.items()]
        folders_ += [f"${name} = {value}" for name, value in self.declared_folders]
        code = [f"@{name} = {source_as_hop(source, blueprint.PROCESSORS)}" for source, name in self.processors.items()]
        code += [f"+{name} = {source_as_hop(source, blueprint.POSTPROCESSORS)}" for source, name in self.steps.items()]
        variables = self.variables("\n".join([*folders_, *code, *hoppers]))
        out += ["", *variables] if variables else []
        out += ["", "// folders", *folders_] if folders_ else []
        out += ["", "// processors and postprocessors", *code] if code else []
        out += ["", "// hoppers", *hoppers, "", "// graph", *lines]
        if self.unsaid:
            out += ["", "// not said in hop:"]
            out += [f"//   {line}" for line in self.unsaid]
        return "\n".join(out) + "\n"

    def env_files(self) -> list[str]:
        """The env files the hoppers read. hop has them for the whole stack: hoppers that read others are named."""
        read: dict[tuple[str, ...], list[str]] = {}
        for item in self.stack.hoppers:
            files = item.get("docker", {}).get("env_file")
            if files:
                read.setdefault((files,) if isinstance(files, str) else tuple(files), []).append(item["name"])
        if len(read) > 1:
            self.unsaid += [f"{', '.join(names)} read{'s' if len(names) == 1 else ''} {', '.join(files)}, and hop has the "
                            "same env files for every hopper" for files, names in read.items()]
        return list(next(iter(read))) if len(read) == 1 else []

    def variables(self, printed: str) -> list[str]:
        """The variables that what's printed names, the shares' first. An organization's (PROCESSORS) is only
        declared when it has a default: a short name is written through it by itself."""
        named = [*(path[2:-1] for path in self.roots if path.startswith("$")),
                 *(name for name in self.stack.variables if f"${{{name}}}" in printed)]
        found = []
        for name in dict.fromkeys(named):
            default = self.stack.variables.get(name)
            found.append(f"var <{name}>" + ("" if default is None else f" = {quote(doubled(default))}"))
        for name in (blueprint.PROCESSORS, blueprint.POSTPROCESSORS):
            if self.stack.variables.get(name) is not None and not any(line.startswith(f"var <{name}>") for line in found):
                found.append(f"var <{name}> = {quote(doubled(self.stack.variables[name]))}")
        return found

    # -- folders ---------------------------------------------------------------------------------

    def root_of(self, path: str) -> str:
        """The share a folder is in, named the first time."""
        root = next((root for root in self.roots if path == root or path.startswith(root + "/")), None)
        if root is None:
            variable = design.VARIABLE.match(path)
            root = variable[0] if variable else next(
                (share for share in self.shares if path == share or path.startswith(share + "/")), share_of(path, {}))
            self.roots[root] = self.name_for(root, slug(root[2:-1] if variable else PurePosixPath(root).name))
        return root

    def name_for(self, key: str, made: str) -> str:
        """A folder's name: the one the .hop there has for it, or one that isn't taken."""
        if key in self.names.folders:
            return self.names.folders[key]
        found = free_name(made, self.taken)
        self.taken.add(found)
        return found

    def folder(self, path: str, template: str | None = None) -> str:
        """A named folder's $name, declared the first time."""
        key = path + ("/" + template if template else "")
        if key in self.named:
            return self.named[key]
        root = self.root_of(path)
        rest = path[len(root):].strip("/")
        inside = "/".join(part for part in (doubled(rest), template) if part)
        name = self.roots[root]
        if inside:
            plain = [*rest.split("/"), *re.sub(r"\{[^}]*\}", "", template or "").split("/")]
            name = self.name_for(key, slug("_".join([name, *filter(None, plain)])))
            self.declared_folders.append((name, f"${self.roots[root]}({quote(inside)})"))
        self.named[key] = f"${name}"
        return self.named[key]

    def where(self, item: Item, key: str) -> str | None:
        """One of a hopper's folders, whole; None when that depends on an input it hasn't got."""
        return places(item, self.stack.variables).get(key)

    # -- a hopper's parentheses -----------------------------------------------------------------

    def hopper(self, item: Item) -> str:
        parts = [self.processor(item)]
        steps = item.get("postprocess", [])
        parts += [self.step(step) for step in steps]
        if self.feeding(item) and not any(step.get("name") == blueprint.DELETE_STEP for step in steps):
            self.unsaid.append(f"{item['name']} keeps what it takes from its chain folder (no delete): "
                               "hop's | and 2| always delete")
        if self.workspace_by_hand(item):
            self.unsaid.append(f"{item['name']}'s HOPPER_WORKSPACE, {item['workspace']}")
        more = [key for key in item.get("docker", {}) if key not in STARTED_BY]
        if more:
            self.unsaid.append(f"{item['name']}'s container: {', '.join(more)}")
        parameters, settings = preprocessor.written(self.settings(item))
        if parameters:
            parts.insert(0, self.call("^" + preprocessor.BASE, parameters))
        parts += [f"{name}={quote(value)}" for name, value in settings.items()]
        return f"#{item['name']} = ({' '.join(parts)})"

    def processor(self, item: Item) -> str:
        said = item.get("process", {})
        source, name = said.get("location"), said.get("name", contract.MOVE)
        if source is None:
            if name in contract.WHOLE:
                return f"@{name}"
            rules = self.move_rules(item)
            if rules and rules[-1].destination is None:     # globs placed as they arrived
                return self.call("@move", rules[-1].globs)
            return "@move"
        if self.refused(item):
            self.unsaid.append(f"{item['name']}'s HOPPER_PROCESS, which hopper can't read")
            return "@move"
        if source not in self.processors:
            self.processors[source] = self.names.processors.get(source) or free_name(
                slug(self.called(said)), {*self.processors.values(), *self.names.processors.values(), *OWN})
        return self.call(f"@{self.processors[source]}", said.get("arguments", []))

    @staticmethod
    def refused(item: Item) -> bool:
        """Whether it's a command that hopper can't read, kept in its own words (yaml.Reader.commands)."""
        said = item.get("process", {})
        return said.get("kind") == contract.PATH and not said["location"].startswith(("/", "$"))

    @staticmethod
    def called(said: Item) -> str:
        """What a processor or a step is called."""
        where = contract.split_address(said["location"]) if said["kind"] == contract.GIT else (said["location"],)
        return contract.Source(said["kind"], *where).name

    def step(self, said: Item) -> str:
        source = said.get("location")
        if source is None:
            return self.call(f"+{said['name']}", said.get("arguments", []))
        if source not in self.steps:
            self.steps[source] = self.names.steps.get(source) or free_name(
                slug(self.called(said)), {*self.steps.values(), *self.names.steps.values(), *OWN})
        return self.call(f"+{self.steps[source]}", said.get("arguments", []))

    @staticmethod
    def call(name: str, arguments) -> str:
        return f"{name}({' '.join(quote(a) for a in arguments)})" if arguments else name

    def workspace_by_hand(self, item: Item) -> bool:
        """Whether a hopper's workspace is somewhere hop wouldn't have put it, and has no way to say."""
        given, watched = item.get("workspace"), item.get("input")
        if not given or not watched:
            return False
        usual = folders.default_workspace(item["name"])
        output = self.where(item, "output")
        places = [folders.beside(watched, usual), *(f"{share_of(path, self.stack.variables)}/{usual}" for path in (watched, output))]
        return self.where(item, "workspace") not in places

    def settings(self, item: Item) -> dict[str, str]:
        """A hopper's own settings, as hop says them (NAME=value in its parentheses). What it can't say is named:
        a preprocessor's setting that's a variable, a value of several lines, a name hop doesn't take
        (foo.bar), and what's left to the stack's env file."""
        said = {}
        for name, value in variables_of(item).items():
            if name in contract.SHAPE:
                continue
            of_the_preprocessor = any(name == one.variable for one in preprocessor.PARAMETERS)
            if name in CONTAINER or "\n" in value or not SETTING.fullmatch(f"{name}=") or of_the_preprocessor and design.VARIABLE.search(value):
                self.unsaid.append(f"{item['name']}'s {name}, which hop {'leaves to the env file' if name in CONTAINER else 'can' + chr(39) + 't write'}")
            else:
                said[name] = value
        return said

    # -- the graph -------------------------------------------------------------------------------

    def is_chain(self, path: str | None) -> bool:
        """Whether a folder is one between hoppers, or the stack's own, which holds them."""
        return folders.chain(path) is not None

    def feeding(self, item: Item) -> list[tuple[str, str, bool]]:
        """What feeds a hopper through its chain folder: each feeder, by which exit, and whether that folder is a
        part of its output, one branch of several."""
        if not self.is_chain(item.get("input")):
            return []
        watched, found = graph.input_of(self.graph, item["name"]), []
        for name in self.items:
            if name in graph.filling(self.graph, watched):
                found.append((name, OUTPUT, graph.exit_of(self.graph, name, OUTPUT) != watched))
            if name in graph.setting_aside(self.graph, watched):
                found.append((name, UNPROCESSED, False))
        return found

    def branch_taker(self, item: Item) -> bool:
        """Whether a hopper takes a branch of a move's fan-out: its line is printed after
        its feeder's, in the order of the feeder's rules."""
        first = next(iter(self.feeding(item)), None)
        return first is not None and first[2] and self.branch_globs(first[0], item["name"]) is not None

    def lines(self, item: Item) -> list[str]:
        """A hopper's lines in the graph: its own, then one for each of its rules. The rules are read
        before its output, though they're printed after it: a folder is declared, and gets its name,
        the first time it's met."""
        line = self.fed(item)
        template = self.output_template(item)
        rules = [] if template else self.rule_lines(item)
        output, aside = self.where(item, "output"), self.where(item, "unprocessed")
        if output and not self.is_chain(output) and (item.get("output") or template):
            line += f" > {self.folder(output, template)}"
        if item.get("unprocessed") and aside and not self.is_chain(aside):
            line += f" 2> {self.folder(aside)}"
        return [line, *rules]

    def fed(self, item: Item) -> str:
        """How a hopper's line starts: the folder it watches, or the hopper that feeds it."""
        name, watched = f"#{item['name']}", item.get("input")
        if watched is None:
            return name
        if not self.is_chain(watched):
            return f"{self.folder(watched)} > {name}"
        if not self.feeding(item):
            self.unsaid.append(f"{item['name']}'s input, a chain folder nothing fills")
            return name
        (feeder, exit, is_branch), *others = self.feeding(item)
        for other, *_ in others:
            self.unsaid.append(f"#{other} feeds {item['name']} too: hop names a folder for several "
                               "hoppers to fill")
        if exit == UNPROCESSED:
            return f"#{feeder} 2| {name}"
        globs = (self.branch_globs(feeder, item["name"]) or []) if is_branch else []
        return " ".join([f"#{feeder}", *(quote(g) for g in globs), "|", name])

    # -- move's rules, as graph lines --------------------------------------------------------------

    def move_rules(self, item: Item) -> list[blueprint.Rule]:
        """The rules of a hopper that runs move; none for any other."""
        said = item.get("process", {})
        if "location" in said or said.get("name", contract.MOVE) in contract.WHOLE:
            return []
        return blueprint.move_rules(said.get("arguments", []))

    def placing_rules(self, item: Item) -> list[blueprint.Rule]:
        """The rules that say where files go. A last one that doesn't is printed as move's own
        argument, @move(GLOBS) (processor)."""
        rules = self.move_rules(item)
        return rules[:-1] if rules and rules[-1].destination is None else rules

    def output_template(self, item: Item) -> str | None:
        """The fields every file is placed by, when one rule without globs says it for all of them:
        they're printed as the output's own."""
        rules = self.placing_rules(item)
        return rules[0].destination if len(rules) == 1 and not rules[0].globs else None

    def rule_lines(self, item: Item) -> list[str]:
        """A line for each rule, in their order. One into a branch is its taker's own line; any more
        into the same branch are `#h GLOBS | #taker`."""
        me = item["name"]
        takers = {name: one for name, one in self.items.items() if any(feeder == me and is_branch for feeder, _, is_branch in self.feeding(one))}
        found = []
        printed = set()                     # the takers whose own line is there
        for rule in self.placing_rules(item):
            destination = rule.destination or FOLLOWS
            globs = " ".join(quote(g) for g in rule.globs) or "*"
            branch = destination.split("/", 1)[0]
            if branch not in takers or destination != f"{branch}/{FOLLOWS}":
                found += self.folder_line(item, globs, destination)
            elif branch in printed:
                found.append(f"#{me} {globs} | #{branch}")
            elif self.feeding(takers[branch])[0][0] == me:
                found += self.lines(takers[branch])
                printed.add(branch)
        return found

    def folder_line(self, item: Item, globs: str, destination: str) -> list[str]:
        """`#h GLOBS > $folder`, for a rule into a folder in the output; none, and a note, when hop
        can't say it."""
        output = self.where(item, "output")
        rule = f"{item['name']}'s rule {globs} -> {destination}"
        if output is None:
            self.unsaid.append(f"{rule}, without an input to go from")
            return []
        if self.is_chain(output):
            self.unsaid.append(f"{rule}, into a chain folder: hop says that only for a branch")
            return []
        if destination == FOLLOWS:
            given = self.folder(output)
        elif destination.endswith(f"/{FOLLOWS}"):
            given = self.folder(f"{output}/{destination.removesuffix(f'/{FOLLOWS}')}")
        else:
            given = self.folder(output, destination)
        return [f"#{item['name']} {globs} > {given}"]

    def branch_globs(self, feeder: str, branch: str) -> list[str] | None:
        """The globs of the first rule into a branch (None: there's no rule into it)."""
        return next((rule.globs for rule in self.move_rules(self.items[feeder]) if rule.destination == f"{branch}/{FOLLOWS}"), None)
