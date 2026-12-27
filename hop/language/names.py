"""Stage 3: every name looked up.

Four namespaces, one per sigil (#movies and $movies are two things), and the
stack variables. Declarations come in any order, so every name is collected
first and resolved after, following bindings to what they're made from:

    @filebot_tmdb(-non-strict)   a repository, with every binding's arguments added
    $movies_in                   its root ($movies, a share) and the folders inside it
    +video_junk                  cleanup, with its globs
    ^patient                     hopper's settings, the ones ^base(...) gives

A folder's place comes from its lineage, never from comparing strings: two
folders are inside one another when they share a root and one's parts start
the other's.

hopper's own processors, @move, @all and @none, and its one preprocessor, ^base,
are declared before the file starts. A step that's never declared is one of
hopper's own (+delete, +cleanup, +notify): its name is passed on as it is. A
step declared from a source (+print = print:v1, +jellyfin = jellyfin:v1.0) is
a postprocessor.

A short name is written through its organization's stack variable: a
processor's ${PROCESSORS}/filebot.git@v1, a postprocessor's
${POSTPROCESSORS}/print.git@v1. The file may declare either; undeclared, it's
taken as written, its value from the env file. So is any variable that a folder
uses ($movies = <MOVIES>). Whether the env file has it is formats.read's to ask.
With a catalog of processors at hand (find_processor), a
processor's short name must be in it. What comes out is each one's source, the
first word of its command in hopper's settings.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from hopper.spec import contract

from .. import blueprint
from ..compose import project_name_problem
from . import preprocessor
from .mistakes import HopError, Mistake, error_at
from .parse import Assembly, Call, Declaration, Program
from .tokens import Token

BUILT_IN_PROCESSORS = ("move", *contract.WHOLE)         # and all and none: a command in a word
BUILT_IN = {"processor": BUILT_IN_PROCESSORS, "preprocessor": (preprocessor.BASE,)}
SHORT_NAME = re.compile(r"(?P<name>[A-Za-z0-9._-]+)(:(?P<tag>[A-Za-z0-9._+-]+))?")
VERSIONED = re.compile(r"(?P<address>[^/].*[^/]/[^/:@]+):(?P<tag>[A-Za-z0-9._+-]+)")      # not a port: that's before the last /


@dataclass
class Variable:
    name: str
    default: str | None         # None: the env file has to have it
    line: int                   # where it's declared, else first used
    column: int
    declared: bool = True       # False: PROCESSORS or POSTPROCESSORS, used by a short name

    @property
    def spelled(self) -> str:
        """As compose reads it: ${MOVIES:-/volume2/movies}, ${INBOX:?} with no default, and
        ${PROCESSORS} when the file uses it without declaring it."""
        if not self.declared:
            return f"${{{self.name}}}"
        if self.default is None:
            return f"${{{self.name}:?}}"
        return f"${{{self.name}:-{self.default}}}"


@dataclass
class Folder:
    name: str
    root: str                   # its share as compose spells it: /volume2/movies, ${MOVIES:-...}
    root_name: str              # the $name that root was declared as
    parts: tuple[str, ...]      # where it is inside the root
    template: str | None        # a destination's fields: {mtime:%Y/%m}/{name}
    line: int

    @property
    def path(self) -> str:
        return "/".join([self.root, *self.parts])

    def holds(self, other: "Folder") -> bool:
        """Whether other is this folder or inside it, by lineage."""
        return other.root_name == self.root_name and other.parts[:len(self.parts)] == self.parts

    def inside(self, outer: "Folder") -> tuple[str, ...]:
        """Where it is inside outer (which holds it)."""
        return self.parts[len(outer.parts):]


@dataclass
class Processor:
    name: str
    kind: str                   # "move", "all", "none" (hopper's own), "repo", "folder"
    source: str | None = None   # a repository's address (@ref), or a folder: HOPPER_PROCESS's first word
    pinned: bool = True
    arguments: list[str] = field(default_factory=list)
    line: int = 0               # where its source is declared
    origin: str = ""            # the processor that declared it (@filebot for @filebot_tmdb)

    def __post_init__(self) -> None:
        self.origin = self.origin or self.name


@dataclass
class Hopper:
    name: str
    processor: Processor
    steps: list[list[str]]
    settings: dict[str, str]    # its own, outside the HOPPER_ shape settings
    line: int
    column: int
    preprocessor: dict[str, str] | None = None      # the settings its ^ gives (None: it has no ^)


@dataclass
class Names:
    stack: str
    env: list[str]              # the env files, the last one winning
    variables: dict[str, Variable]
    folders: dict[str, Folder]
    processors: dict[str, Processor]
    hoppers: dict[str, Hopper]      # in the order they're declared
    default_preprocessor: dict[str, str] | None = None      # default ^patient: its settings
    steps: dict[str, list[str]] = field(default_factory=dict)   # each declared one, in words


def with_version(source: str) -> str:
    """https://.../filebot:v1.0 as hopper has it, https://.../filebot@v1.0. hop has one way to write a version, a
    colon; @ is a processor here, but an address with one is left as it is."""
    found = VERSIONED.fullmatch(source)
    return f"{found['address']}@{found['tag']}" if found else source


def no_dollar(text: str, token: Token) -> None:
    """A folder's path, and a <NAME>'s default, go into the compose file as they are."""
    if "$" in text.replace("$$", ""):
        raise error_at(f"compose would read a variable at the $ in {text}: write $$ for a dollar sign", token)


def resolve(program: Program, find_processor: Callable[[str], str | None] | None = None) -> Names:
    return Resolver(program, find_processor).run()


class Resolver:
    def __init__(self, program: Program, find_processor):
        self.program = program
        self.find_processor = find_processor
        self.declared: dict[str, dict[str, Declaration]] = {kind: {} for kind in
                                                            ("hopper", "folder", "processor", "step",
                                                             "preprocessor", "variable")}
        self.variables: dict[str, Variable] = {}
        self.folders: dict[str, Folder] = {}
        self.processors: dict[str, Processor] = {name: Processor(name, name) for name in BUILT_IN_PROCESSORS}
        self.steps: dict[str, list[str]] = {}
        self.preprocessors: dict[str, dict[str, str]] = {preprocessor.BASE: {}}
        self.resolving: set[tuple[str, str]] = set()     # bindings being followed now
        self.failed: set[tuple[str, str]] = set()        # said already: not said again
        self.errors: list[Mistake] = []

    def keep_going(self, work, *arguments):
        try:
            return work(*arguments)
        except HopError as error:
            self.errors += [e for e in error.errors if e not in self.errors]
            return None

    def run(self) -> Names:
        stack = self.program.stack
        problem = project_name_problem(stack.text)
        if problem:
            self.errors.append(error_at(problem, stack).errors[0])
        for declaration in self.program.declarations:
            self.keep_going(self.collect, declaration)
        for kind, look_up in (("variable", self.variable), ("folder", self.folder), ("processor", self.processor),
                              ("step", self.step), ("preprocessor", self.preprocessor)):
            for declaration in self.declared[kind].values():
                self.keep_going(look_up, declaration.name)
        hoppers = {}
        for name, declaration in self.declared["hopper"].items():
            made = self.keep_going(self.hopper, declaration)
            if made is not None:
                hoppers[name] = made
        self.keep_going(self.uses)
        default = self.program.default_preprocessor
        default_settings = self.keep_going(self.tuned, default) if default is not None else None
        if self.errors:
            raise HopError(self.errors)
        return Names(stack.text, [file.text for file in self.program.env],
                     self.variables, self.folders, self.processors, hoppers, default_settings, self.steps)

    def collect(self, declaration: Declaration) -> None:
        token = declaration.name
        names = self.declared[token.kind]
        if token.text in names or token.text in BUILT_IN.get(token.kind, ()):
            first = names.get(token.text)
            where = f"line {first.name.line}" if first else "hopper's own"
            raise error_at(f"{token.raw} is declared twice (first: {where})", token)
        names[token.text] = declaration

    def uses(self) -> None:
        """Every hopper and folder the graph names is declared."""
        for link in self.program.links:
            for token in (link.hopper, link.taker, link.folder):
                if token is not None:
                    self.lookup(token)
        for folder in self.program.defaults.values():
            self.lookup(folder)

    def lookup(self, token: Token) -> Declaration:
        declaration = self.declared[token.kind].get(token.text)
        if declaration is None:
            raise error_at(f"{token.raw} is never declared", token)
        return declaration

    def following(self, kind: str, token: Token, work):
        """Follow one binding, guarding against one that leads back to itself;
        a name that failed once is said once."""
        key = (kind, token.text)
        if key in self.failed:
            raise HopError([])
        if key in self.resolving:
            raise error_at(f"{token.raw} is bound from itself, round a circle of bindings", token)
        self.resolving.add(key)
        try:
            return work()
        except HopError:
            self.failed.add(key)
            raise
        finally:
            self.resolving.discard(key)

    # -- stack variables ------------------------------------------------------------------------

    def variable(self, token: Token) -> Variable:
        if token.text not in self.variables:
            declaration = self.declared["variable"].get(token.text)
            at, default = (declaration.name, declaration.value) if declaration else (token, None)
            if default is not None:
                no_dollar(default.text, default)
            self.variables[token.text] = Variable(token.text, default.text if default is not None else None, at.line, at.column)
        return self.variables[token.text]

    # -- folders --------------------------------------------------------------------------------

    def folder(self, token: Token) -> Folder:
        if token.text in self.folders:
            return self.folders[token.text]
        declaration = self.lookup(token)
        made = self.following("folder", token, lambda: self.place(declaration))
        self.folders[token.text] = made
        return made

    def place(self, declaration: Declaration) -> Folder:
        value, name = declaration.value, declaration.name
        if isinstance(value, Call):
            return self.inside(name, value)
        root = self.variable(value).spelled if value.kind == "variable" else self.root(value)
        return Folder(name.text, root, name.text, (), None, name.line)

    def root(self, value: Token) -> str:
        path = value.text
        if not path.startswith("/") or path == "/":
            raise error_at(f"a root is an absolute path or a <VARIABLE>, not {value.raw}", value)
        if path.endswith("/"):
            raise error_at(f"no trailing slash: {path.rstrip('/')}", value)
        if ".." in path.split("/") or "{" in path or "}" in path:
            raise error_at(f"a root is a plain path: {value.raw}", value)
        no_dollar(path, value)
        return path

    def inside(self, name: Token, call: Call) -> Folder:
        if not call.bound or len(call.arguments) != 1:
            raise error_at(f"a folder inside another is bound with one relative path: "
                           f"{name.raw} = {call.name.raw}(sorted)", call.name)
        outer = self.folder(call.name)
        if outer.template is not None:
            raise error_at(f"{call.name.raw} has fields ({outer.template}): nothing goes inside it", call.name)
        argument = call.arguments[0]
        path = argument.text
        if path.startswith("/") or path.startswith(".."):
            raise error_at(f"a folder's argument is relative to {call.name.raw}: no leading / or ..", argument)
        if "}" in path and "{" not in path:
            raise error_at(f"a }} with no {{ before it in {path}", argument)
        where, template = path, None
        if "{" in path:
            before = path[:path.index("{")]
            slash = before.rfind("/")
            where, template = (path[:slash], path[slash + 1:]) if slash >= 0 else ("", path)
        parts = tuple(where.split("/")) if where else ()
        if any(part in ("", ".", "..") for part in parts):
            raise error_at(f"{path} isn't a plain relative path (no empty parts, . or ..)", argument)
        no_dollar(where, argument)
        return Folder(name.text, outer.root, outer.root_name, outer.parts + parts, template, name.line)

    # -- processors --------------------------------------------------------------------------------

    def processor(self, token: Token) -> Processor:
        if token.text in self.processors:
            return self.processors[token.text]
        declaration = self.lookup(token)
        made = self.following("processor", token, lambda: self.bind(token, declaration.value))
        self.processors[token.text] = made
        return made

    def bind(self, token: Token, value: Call | Token) -> Processor:
        if isinstance(value, Token):
            return self.source(token.text, value)
        base = self.processor(value.name)
        return self.with_arguments(base, value, token.text)

    @staticmethod
    def with_arguments(base: Processor, used: Call, name: str) -> Processor:
        """A processor with the arguments a call gives it, after the ones it has."""
        if used.arguments and base.kind in contract.WHOLE:
            does = "places every file as it arrived" if base.kind == contract.ALL else "places nothing"
            raise error_at(f"@{base.kind} {does}, so it takes no arguments (@move takes them)", used.name)
        return Processor(name, base.kind, base.source, base.pinned,
                         base.arguments + [argument.text for argument in used.arguments], base.line, base.origin)

    def source(self, name: str, value: Token) -> Processor:
        """A processor's source: a short name (pinned with :tag), an address, or a folder."""
        text = with_version(value.text)
        if text.startswith(("./", "../")):
            raise error_at(f"{text}: a processor's folder is an absolute path, since it's mounted "
                           "into the hopper at its own path", value)
        if text.startswith("/"):
            return Processor(name, "folder", text.rstrip("/") or "/", line=value.line)
        short = SHORT_NAME.fullmatch(text)
        if short is None:
            pinned = "@" in text.rstrip("/").rsplit("/", 1)[-1]
            return Processor(name, "repo", text, pinned, line=value.line)
        repository, tag = short["name"], short["tag"]
        if blueprint.PROCESSORS not in self.declared["variable"] and self.find_processor is not None \
                and not self.find_processor(repository):
            raise error_at(f"{text}: the catalog of processors has "
                           f"no {repository}; check its name, or give its full address", value)
        address = self.in_organization(blueprint.PROCESSORS, repository, tag, value)
        return Processor(name, "repo", address, tag is not None, line=value.line)

    def in_organization(self, variable: str, repository: str, tag: str | None, at: Token) -> str:
        """A short name's address through its organization's variable:
        ${PROCESSORS}/filebot.git@v1 (${PROCESSORS:-https://...}/... when the file
        gives it a default)."""
        declared = self.variables.setdefault(variable, Variable(variable, None, at.line, at.column, declared=False))
        return f"{declared.spelled}/{repository.removesuffix('.git')}.git" + (f"@{tag}" if tag else "")

    # -- steps ----------------------------------------------------------------------------------

    def step(self, token: Token) -> list[str]:
        """A step's words: a declared one's binding (to another step, or to a source),
        or the name as it is (one of hopper's own)."""
        if token.text in self.steps:
            return self.steps[token.text]
        declaration = self.declared["step"].get(token.text)
        if declaration is None:
            if token.text not in blueprint.OWN_STEPS:
                raise error_at(f"{token.raw} is never declared, and isn't one of hopper's own steps "
                               f"({', '.join(blueprint.OWN_STEPS)}): declare it from its source", token)
            return [token.text]
        value = declaration.value
        name, arguments = (value.name, value.arguments) if isinstance(value, Call) else (value, [])
        words = self.following("step", token, lambda: self.step_base(name) + [a.text for a in arguments])
        self.steps[token.text] = words
        return words

    def step_base(self, name: Token) -> list[str]:
        """What a step is bound to: another step (+cleanup), or a postprocessor's source
        (a short name, pinned with :tag, an address or a file)."""
        if name.kind == "step":
            return self.step(name)
        text = with_version(name.text)
        short = SHORT_NAME.fullmatch(text)
        if text.startswith("/") or short is None:
            return [text]
        return [self.in_organization(blueprint.POSTPROCESSORS, short["name"], short["tag"], name)]

    # -- preprocessors --------------------------------------------------------------------------

    def preprocessor(self, token: Token) -> dict[str, str]:
        """A preprocessor as the settings it gives: none for ^base, the rest by their bindings."""
        if token.text in self.preprocessors:
            return self.preprocessors[token.text]
        declaration = self.declared["preprocessor"].get(token.text)
        if declaration is None:
            raise error_at(f"{token.raw} is never declared: {token.raw} = ^base(...) says what it sets", token)
        made = self.following("preprocessor", token, lambda: self.tuned(declaration.value))
        self.preprocessors[token.text] = made
        return made

    def tuned(self, call: Call) -> dict[str, str]:
        """^patient(--quiet 5m): what ^patient sets, with these parameters over it."""
        return {**self.preprocessor(call.name), **preprocessor.read(call.arguments)}

    # -- hoppers --------------------------------------------------------------------------------

    def hopper(self, declaration: Declaration) -> Hopper:
        name = declaration.name
        problem = contract.name_problem(name.text)
        if problem:
            raise error_at(problem.replace(repr(name.text), name.raw), name)
        parts: Assembly = declaration.value
        used = parts.processors[0]
        if used.name.text not in self.processors and used.name.text not in self.declared["processor"]:
            raise error_at(f"{used.name.raw} is never declared", used.name)
        base = self.processor(used.name)
        processor = self.with_arguments(base, used, base.name)
        steps = [self.step(step.name) + [argument.text for argument in step.arguments] for step in parts.steps]
        tuned = self.tuned(parts.preprocessor) if parts.preprocessor is not None else None
        settings = self.settings_of(parts, tuned or {})
        return Hopper(name.text, processor, steps, settings, name.line, name.column, tuned)

    @staticmethod
    def settings_of(parts: Assembly, tuned: dict[str, str]) -> dict[str, str]:
        """The settings in a hopper's parentheses, FILEBOT_IDS=ids.txt. Not the graph's to say, not a
        secret, and not one its preprocessor gives (tuned)."""
        settings: dict[str, str] = {}
        for setting in parts.settings:
            if setting.name in blueprint.SETTINGS:
                raise error_at(f"{setting.name} is the graph's to say (its processor, steps and folders), "
                               "not a setting", setting.token)
            if blueprint.is_secret(setting.name):
                raise error_at(f"{setting.name} is a secret: it lives only in the env file", setting.token)
            if setting.name in settings:
                raise error_at(f"{setting.name} is set twice", setting.token)
            if setting.name in tuned:
                raise error_at(f"{setting.name} is set twice: {parts.preprocessor.name.raw} gives it too",
                               setting.token)
            settings[setting.name] = setting.value
        return settings
