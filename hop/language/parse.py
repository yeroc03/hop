"""Stage 2: tokens into a tree: the header, the declarations, and the graph lines.

Each statement is one logical line, and its first tokens say which grammar it
follows:

    stack NAME / env FILE ... / default ^p > $f 2> $g
                                                   a keyword (stack is also
                                                   written name, env environment)
    X = ...                                        a declaration; the sigil left
                                                   of = says what the right is
    var <NAME>, var <NAME> = ...                   a stack variable declared, whose value can be outside the file: in
                                                   the env file (var can be left out before an =)
    anything else                                  a graph line

A graph line is read left to right, as | reads: a folder before the first
hopper feeds it, each redirection (> $f, 2> $f) belongs to the hopper just
before it, words before a > or | are globs (move's rules), and | or 2| leads
to the next hopper. Hoppers never bind, so #name( on a graph line is always
a hopper defined where it's first used.

Nothing is looked up here: names are only names. Every error found is kept,
one per statement, and raised together at the end.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .mistakes import HopError, error_at
from .tokens import NAMED, SIGILS, Token

# Each keyword, and the Statement method that reads it: two have a second spelling.
KEYWORDS = {"stack": "stack", "name": "stack", "env": "env", "environment": "env", "default": "default", "var": "var"}
SETTING = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
FILE_NAME = re.compile(r"[\w./][\w ./+@-]*")         # an env file's, which means nothing else in YAML
REDIRECTIONS = ("fill", "aside")            # > and 2>, to a folder
PIPES = ("pipe", "aside_pipe")              # | and 2|, to a hopper
WHAT = {"hopper": "a hopper", "folder": "a folder", "processor": "a processor", "step": "a step",
        "preprocessor": "a preprocessor", "variable": "a stack variable"}
NO_STACK = "a .hop file starts with its stack's name: stack NAME"
LEFT_OUT = "⋯ marks what a reading of a stack left out: the compiler can't build it"


@dataclass
class Call:
    """A name with any arguments fixed: @filebot(TheMovieDB "{ny} {vf}"), +cleanup(*.nfo),
    $movies(_download), ^base(--quiet 10m), or just @move."""
    name: Token
    arguments: list[Token] = field(default_factory=list)
    bound: bool = False         # written with parentheses


@dataclass
class Setting:
    """NAME=value in a hopper's parentheses: a setting of the hopper's own (FILEBOT_IDS=...)."""
    name: str
    value: str
    token: Token


@dataclass
class Assembly:
    """A hopper's parts: (^preprocessor @processor(...) NAME=value +step +step)."""
    open: Token
    preprocessor: Call | None = None
    processors: list[Call] = field(default_factory=list)       # one, if it's right
    steps: list[Call] = field(default_factory=list)
    settings: list[Setting] = field(default_factory=list)


@dataclass
class Declaration:
    """name = value. The value is a Call (binding), an Assembly (a hopper), a
    word or a variable token (a root, a processor's source, a default), or None
    (var <NAME>: the env file has its value)."""
    name: Token
    value: Call | Assembly | Token | None

    @property
    def kind(self) -> str:
        return self.name.kind


@dataclass
class Link:
    """One fact a graph line states, before names are looked up."""
    kind: str                   # "watch", "fill", "aside", "pipe", "aside_pipe"
    hopper: Token               # the hopper it's about (a pipe's feeder)
    folder: Token | None = None
    taker: Token | None = None  # a pipe's
    globs: list[Token] = field(default_factory=list)
    line: int = 0


@dataclass
class Program:
    stack: Token | None = None
    env: list[Token] = field(default_factory=list)      # the env files, the last one winning
    declarations: list[Declaration] = field(default_factory=list)
    defaults: dict[str, Token] = field(default_factory=dict)    # "fill", "aside" -> folder
    default_preprocessor: Call | None = None
    links: list[Link] = field(default_factory=list)     # in the file's order (move's rules keep it)


def parse(found: list[Token]) -> Program:
    program = Program()
    errors = []
    for number, statement in enumerate(statements(found)):
        try:
            Statement(program, statement, number).read()
        except HopError as error:
            errors += error.errors
    if not errors and program.stack is None:        # an empty file, or only comments
        raise error_at(NO_STACK, Token("end", "", 1, 1))
    if errors:
        raise HopError(errors)
    return program


def statements(found: list[Token]) -> list[list[Token]]:
    grouped, current = [], []
    for token in found:
        if token.kind == "end":
            if current:
                grouped.append(current)
            current = []
        else:
            current.append(token)
    if current:
        grouped.append(current)
    return grouped


def check_comment_space(token: Token) -> None:
    """//note where nothing or a glob goes: a comment, to whoever wrote it. (tokens can't say so: after
    an = it may be a path.)"""
    if token.kind == "word" and not token.quoted and token.raw.startswith("//"):
        raise error_at("a comment is // and a space: // like this", token)


class Statement:
    """One statement, read into the program."""

    def __init__(self, program: Program, tokens: list[Token], number: int):
        self.program = program
        self.tokens = tokens
        self.number = number
        self.at = 0

    # -- moving through the tokens ------------------------------------------------------------

    def peek(self, ahead: int = 0) -> Token | None:
        at = self.at + ahead
        return self.tokens[at] if at < len(self.tokens) else None

    def take(self) -> Token:
        token = self.tokens[self.at]
        self.at += 1
        return token

    def expect(self, kinds: tuple[str, ...], message: str) -> Token:
        token = self.peek()
        if token is None or token.kind not in kinds:
            raise error_at(message, token or self.tokens[-1])
        return self.take()

    def done(self) -> bool:
        return self.at >= len(self.tokens)

    def nothing_more(self, after: str) -> None:
        token = self.peek()
        if token is not None:
            if token.kind == "more":
                raise error_at(LEFT_OUT, token)
            check_comment_space(token)
            raise error_at(f"nothing goes after {after}, not {token.raw}", token)

    # -- which grammar --------------------------------------------------------------------------

    def read(self) -> None:
        first = self.tokens[0]
        if first.kind == "word" and not first.quoted and first.text in KEYWORDS:
            keyword = KEYWORDS[first.text]
            if keyword != "stack" and self.program.stack is None:
                raise error_at(NO_STACK, first)
            getattr(self, keyword)()
        elif self.program.stack is None:
            raise error_at(NO_STACK, first)
        elif len(self.tokens) > 1 and self.tokens[1].kind == "equals":
            self.declaration()
        elif first.kind == "variable" and len(self.tokens) == 1:
            raise error_at(f"{first.raw} by itself says nothing: write var {first.raw}, or leave it out when a folder uses it "
                           f"($share = {first.raw})", first)
        else:
            self.graph_line()

    # -- the header -----------------------------------------------------------------------------

    def stack(self) -> None:
        first = self.take()
        if self.program.stack is not None:
            raise error_at(f"a .hop file is one stack: it's already called {self.program.stack.text}", first)
        if self.number != 0:
            raise error_at(f"{first.text} NAME is the first line (comments aside)", first)
        self.program.stack = self.expect(("word",), f"{first.text} is followed by the stack's name")
        self.nothing_more("the stack's name")

    def env(self) -> None:
        first = self.take()
        if self.done():
            raise error_at(f"{first.text} is followed by the env file's name (stack.env), or several", first)
        while not self.done():
            check_comment_space(self.peek())
            file = self.expect(("word",), f"only env files' names go after {first.text}, with a space between them")
            if not FILE_NAME.fullmatch(file.text):
                raise error_at(f"{file.raw} can't be an env file's name: letters, digits, spaces and . / _ - + @", file)
            if any(file.text == other.text for other in self.program.env):
                raise error_at(f"{file.raw} is there twice: once says where it goes, and the last file wins", file)
            self.program.env.append(file)

    def default(self) -> None:
        first = self.take()
        if self.done():
            raise error_at("default is followed by ^preprocessor, > $folder, 2> $folder, or several", first)
        while not self.done():
            if self.peek().kind == "preprocessor":
                already = self.program.default_preprocessor
                if already is not None:
                    raise error_at(f"the stack's default preprocessor is already {already.name.raw}", self.peek())
                self.program.default_preprocessor = self.call()
                continue
            operator = self.expect(("fill", "aside"),
                                   "default sets ^preprocessor, > $folder and 2> $folder: nothing else")
            folder = self.expect(("folder",), f"{operator.raw} is followed by a $folder")
            kind = operator.kind
            if kind in self.program.defaults:
                raise error_at(f"the stack's default {operator.raw} is already "
                               f"${self.program.defaults[kind].text}", operator)
            self.program.defaults[kind] = folder

    # -- declarations ---------------------------------------------------------------------------

    def var(self) -> None:
        """var <NAME>, with a default or without. It's the one thing that can be declared and not defined: its value
        can be in the env file."""
        first = self.take()
        if self.peek() is None or self.peek().kind != "variable":
            raise error_at("var is followed by a variable: var <MOVIES>", self.peek() or first)
        if self.peek(1) is not None and self.peek(1).kind == "equals":
            self.declaration()
            return
        name = self.take()
        self.nothing_more(f"var {name.raw}")
        self.program.declarations.append(Declaration(name, None))

    def declaration(self) -> None:
        name = self.take()
        self.take()                         # =
        if name.kind not in NAMED + ("variable",):
            raise error_at(f"only a #hopper, $folder, ^preprocessor, @processor, +step or <VARIABLE> is "
                           f"declared, not {name.raw}", name)
        if self.done():
            raise error_at(f"{name.raw} = what? nothing follows the =", name)
        if name.kind == "hopper":
            open = self.expect(("open",), f"a hopper is made of parts in parentheses: {name.raw} = (@processor +step)")
            value = self.assembly(open)
        elif name.kind == "variable":
            value = self.expect(("word",), f"{name.raw}'s default is a value: {name.raw} = /volume2/movies")
        else:
            value = self.value_of(name)
        self.nothing_more(f"{name.raw}'s value")
        self.program.declarations.append(Declaration(name, value))

    def value_of(self, name: Token) -> Call | Token:
        """The right side of a processor's, step's, folder's or preprocessor's declaration."""
        token = self.peek()
        if name.kind == "preprocessor" and token.kind == "word":
            raise error_at(f"hopper has one preprocessor, ^base, so it's set, not given a source: "
                           f"{name.raw} = ^base(--quiet 10m)", token)
        if token.kind == "word":            # a source: a processor's, or a postprocessor's
            return self.take()
        if token.kind == "variable":
            if name.kind != "folder":
                raise error_at(f"a stack variable is a folder's root ($share = {token.raw}), "
                               f"not {WHAT[name.kind]}", token)
            return self.take()
        if token.kind in NAMED:
            if token.kind != name.kind:
                raise error_at(f"{name.raw} is {WHAT[name.kind]}, but {token.raw} is {WHAT[token.kind]}: "
                               "the sigil left of = says what results", token)
            return self.call()
        raise error_at(f"{token.raw} can't be {name.raw}'s value", token)

    def call(self) -> Call:
        """A name, and its arguments if parentheses follow it straight away."""
        name = self.take()
        following = self.peek()
        if following is None or following.kind != "open":
            return Call(name)
        if not following.attached:
            raise error_at(f"no space between a name and its parentheses: {name.raw}(...)", following)
        self.take()
        arguments = []
        while True:
            token = self.peek()
            if token is None:
                raise error_at(f"{name.raw}'s ( is never closed", following)
            if token.kind == "close":
                self.take()
                return Call(name, arguments, bound=True)
            if token.kind == "open":
                raise error_at("a ( inside arguments: quote it, or bind in a declaration of its own", token)
            self.take()
            if token.kind != "word":            # an argument that looks like a name: text
                token = Token("word", token.raw, token.line, token.column, token.raw)
            arguments.append(token)

    def assembly(self, open: Token) -> Assembly:
        made = Assembly(open)
        while True:
            token = self.peek()
            if token is None:
                raise error_at("this ( is never closed", open)
            if token.kind == "close":
                self.take()
                break
            if token.kind == "preprocessor":
                if made.preprocessor is not None:
                    raise error_at(f"a hopper has one preprocessor: it's already {made.preprocessor.name.raw}", token)
                if made.processors or made.steps or made.settings:
                    raise error_at(f"a preprocessor goes first, before the processor: ({token.raw} @processor +step)",
                                   token)
                made.preprocessor = self.call()
            elif token.kind == "processor":
                made.processors.append(self.call())
            elif token.kind == "step":
                made.steps.append(self.call())
            elif token.kind == "word" and token.raw in SIGILS:
                raise error_at(f"a sigil is always followed by a name ({token.raw}name)", token)
            elif token.kind == "word" and SETTING.match(token.raw):
                self.take()
                name, _, value = token.text.partition("=")
                made.settings.append(Setting(name, value, token))
            else:
                raise error_at(f"a hopper's parts are its preprocessor (^name), its processor (@name), its "
                               f"steps (+name) and its settings (NAME=value): {token.raw} is none of these", token)
        if not made.processors:
            raise error_at("every hopper names its process: an empty hopper is (@processor ...)", open)
        if len(made.processors) > 1:
            raise error_at(f"a hopper runs one processor, not {len(made.processors)}", made.processors[1].name)
        return made

    # -- graph lines ----------------------------------------------------------------------------

    def graph_line(self) -> None:
        hoppers = self.line_start()
        while not self.done():
            globs = self.globs()
            operator = self.peek()
            if operator is None:
                raise error_at("globs go somewhere: > $folder or | #hopper after them", globs[-1])
            if globs and len(hoppers) > 1:
                raise error_at("globs are one hopper's rules: give each its own line", globs[0])
            if globs and operator.kind in ("aside", "aside_pipe"):
                raise error_at(f"no globs before {operator.raw}: move's rules choose what's placed, "
                               "not what's set aside", globs[0])
            if operator.kind in REDIRECTIONS:
                self.redirection(hoppers, globs)
            elif operator.kind in PIPES:
                hoppers = [self.pipe(hoppers, globs)]
            elif operator.kind == "more":
                raise error_at(LEFT_OUT, operator)
            else:
                raise error_at(f"expected >, 2>, | or 2| here, not {operator.raw}", operator)

    def line_start(self) -> list[Token]:
        """The hoppers a line starts with, and the folder that feeds them, if it starts with one."""
        first = self.peek()
        if first.kind == "folder":
            self.take()
            self.expect(("fill",), f"a line starting with a folder feeds a hopper: {first.raw} > #hopper")
            hoppers = self.hoppers()
            if len(hoppers) > 1:
                raise error_at("a folder feeds one hopper", first)
            self.link("watch", hoppers[0], folder=first)
            return hoppers
        if first.kind != "hopper":
            raise error_at(f"a line is a keyword (stack, env, default), a declaration (X = ...), or "
                           f"a graph line starting with a $folder or #hopper: not {first.raw}", first)
        hoppers = self.hoppers()
        if self.done():
            raise error_at(f"{first.raw} alone says nothing: give it a > $folder, 2> $folder or | #hopper", first)
        return hoppers

    def globs(self) -> list[Token]:
        found = []
        while self.peek() is not None and self.peek().kind == "word":
            check_comment_space(self.peek())
            found.append(self.take())
        return found

    def redirection(self, hoppers: list[Token], globs: list[Token]) -> None:
        """> $folder or 2> $folder, for the hoppers just before it."""
        operator = self.take()
        target = self.peek()
        if target is not None and target.kind == "hopper":
            raise error_at(f"{operator.raw} puts files in a $folder: a hopper is fed with |", target)
        folder = self.expect(("folder",), f"{operator.raw} is followed by a $folder")
        for hopper in hoppers:
            self.link(operator.kind, hopper, folder=folder, globs=globs)
        after = self.peek()
        if after is not None and after.kind == "hopper":
            raise error_at(f"a folder after {operator.raw} ends there: feed {after.raw} "
                           f"from it on a line of its own ({folder.raw} > {after.raw})", after)
        if after is not None and after.kind not in (*REDIRECTIONS, *PIPES, "word"):
            raise error_at(f"{after.raw} can't follow {folder.raw} here", after)

    def pipe(self, hoppers: list[Token], globs: list[Token]) -> Token:
        """| #taker or 2| #taker, from the hopper just before it. The line goes on from the taker."""
        operator = self.take()
        if len(hoppers) > 1:
            raise error_at(f"{operator.raw} joins one hopper to the next", operator)
        takers = self.hoppers()
        if len(takers) > 1:
            raise error_at(f"{operator.raw} leads to one hopper", takers[1])
        self.link(operator.kind, hoppers[0], taker=takers[0], globs=globs)
        return takers[0]

    def link(self, kind: str, hopper: Token, **more) -> None:
        self.program.links.append(Link(kind, hopper, line=self.tokens[0].line, **more))

    def hoppers(self) -> list[Token]:
        """One hopper, or several with commas (#take, #encode 2> $unsorted); a
        hopper followed by ( is defined here."""
        found = []
        while True:
            hopper = self.expect(("hopper",), "a #hopper goes here")
            following = self.peek()
            if following is not None and following.kind == "open":
                if not following.attached:
                    raise error_at(f"no space between a hopper and its parts: {hopper.raw}(@processor ...)",
                                   following)
                self.take()
                self.program.declarations.append(Declaration(hopper, self.assembly(following)))
            found.append(hopper)
            if self.peek() is None or self.peek().kind != "comma":
                return found
            self.take()
