"""Variables: the ${NAMES} in a compose file, as compose reads them.

    ${NAME}  $NAME           its value
    ${NAME:-default}         or this, when it's unset or empty (${NAME-default}: unset only)
    ${NAME:?message}         it has to have one (${NAME?message}: it has to be set)
    ${NAME:+other}           this instead, when it has one
    $$                       a dollar sign

A default can hold variables of its own. ``fill`` gives the text compose would use, and
``fill_known`` as much of it as the values say. ``read_env`` reads an env file, where they come from.
``by_name`` and ``spelled`` go to a .stack and back, where a variable is ${NAME} and its default is kept apart: that's
how a stack is passed around, since nobody can tell from outside which variables are secrets. ``for_compose`` is for a
text of our own that compose has to pass on as it is, and ``as_typed`` takes it back.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator, Mapping

START = re.compile(r"\$(?:(?P<dollar>\$)|(?P<bare>[A-Za-z_][A-Za-z0-9_]*)|\{(?P<name>[A-Za-z_][A-Za-z0-9_]*))")
HOW = re.compile(r":?[-?+]")
BY_NAME = re.compile(r"(\$\{[A-Za-z_][A-Za-z0-9_]*\})")


class Unset(Exception):
    """A variable that needs a value and has none."""

    def __init__(self, name: str):
        super().__init__(f"{name} has no value")
        self.name = name


class Unsayable(Exception):
    """What a compose file says and a .stack has no way to. The message says what."""


@dataclass(frozen=True)
class Variable:
    name: str
    how: str = ""               # "", or :- - :? ? :+ +
    other: str = ""             # the default, the message, or what's there instead

    def default(self) -> str | None:
        """Its default, as a .stack has it: None when there is none. Raises Unsayable."""
        if self.how.endswith("+"):
            raise Unsayable(f"{self.written()} is one thing when {self.name} has a value and another when it hasn't: a .stack can't say that")
        if not self.how.endswith("-"):
            return None
        if names(self.other):
            raise Unsayable(f"{self.name}'s default is written with another variable: a .stack can't say that")
        return as_typed(self.other)

    def written(self) -> str:
        return f"${{{self.name}{self.how}{self.other}}}"


def parts(text: str) -> Iterator[str | Variable]:
    """A text in pieces: plain text, and the variables between."""
    at = 0
    while match := START.search(text, at):
        if match.start() > at:
            yield text[at:match.start()]
        at = match.end()
        if match["dollar"]:
            yield "$"
        elif match["bare"]:
            yield Variable(match["bare"])
        else:
            end = _closing(text, at)
            inside = text[at:end]
            how = HOW.match(inside)
            if end == len(text) or (inside and not how):        # ${NAME with no end, or ${NAME!}: not one
                yield text[match.start():end + 1]
            else:
                yield Variable(match["name"], how.group() if how else "", inside[how.end():] if how else "")
            at = end + 1
    if at < len(text):
        yield text[at:]


def _closing(text: str, at: int) -> int:
    """Where the } is that closes a ${ whose name ends here, past the ones opened inside it."""
    depth = 1
    while at < len(text):
        if text.startswith("${", at):
            depth += 1
        elif text[at] == "}":
            depth -= 1
            if depth == 0:
                return at
        at += 1
    return at


def fill(text: str, values: Mapping[str, str]) -> str:
    """The text as compose would have it. Raises Unset for a variable with neither a value nor
    a default: compose would refuse it, or put nothing there."""
    def missing(variable: Variable) -> str:
        raise Unset(variable.name)
    return _text(text, values, missing)


def fill_known(text: str, values: Mapping[str, str]) -> str:
    """The text as compose would have it, but for a variable with neither a value nor a default,
    which stays."""
    return _text(text, values, Variable.written)


def _text(text: str, values: Mapping[str, str], missing: Callable[[Variable], str]) -> str:
    found = []
    for part in parts(text):
        if isinstance(part, str):
            found.append(part)
            continue
        value = values.get(part.name)
        has = bool(value) if part.how.startswith(":") else value is not None
        if part.how.endswith("+"):
            found.append(_text(part.other, values, missing) if has else "")
        elif has:
            found.append(value)
        elif part.how.endswith("-"):
            found.append(_text(part.other, values, missing))
        else:
            found.append(missing(part))
    return "".join(found)


def by_name(text: str, defaults: dict[str, str | None] | None = None) -> str:
    """A text from a compose file as a .stack has it: each variable by its name alone, ${BOOKS}, and its
    default (None: it has none) put in defaults, if it isn't there yet. Raises Unsayable."""
    found = []
    for part in parts(text):
        if isinstance(part, Variable):
            default = part.default()
            if defaults is not None:
                defaults.setdefault(part.name, default)
            part = f"${{{part.name}}}"
        found.append(part)
    return "".join(found)


def spelled(text: str, as_compose: Mapping[str, str]) -> str:
    """by_name, undone: a text from a .stack as compose has it. as_compose is each variable as it's
    written there (${BOOKS:-/volume2/books}); any other $ is text, so it's doubled."""
    return "".join(as_compose.get(part[2:-1], for_compose(part)) if part.startswith("${") else for_compose(part)
                   for part in BY_NAME.split(text))


def for_compose(text: str) -> str:
    """A value with every $ doubled, so compose passes it on as written: the
    last thing done to an argument, after it's quoted for hopper."""
    return text.replace("$", "$$")


def as_typed(text: str) -> str:
    """for_compose, undone: a value from a compose file as the .hop has it."""
    return text.replace("$$", "$")


# -- env files ---------------------------------------------------------------------------------

ENV_LINE = re.compile(r"""^[ \t]*(?:export[ \t]+)?(?P<name>[A-Za-z_][A-Za-z0-9_.]*)[ \t]*[=:][ \t]*
                          (?:'(?P<single>[^']*)'|"(?P<double>(?:\\.|[^"\\])*)"|(?P<plain>[^\n]*))""",
                      re.MULTILINE | re.DOTALL | re.VERBOSE)
COMMENT = re.compile(r"(?:^|\s)#.*")
ESCAPED = re.compile(r"\\(.)", re.DOTALL)
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "$": "$$"}      # \$ is a dollar sign, which $$ says to fill


def read_env(text: str, before: Mapping[str, str] | None = None) -> dict[str, str]:
    """What an env file says, as compose reads it: variables filled in from the lines above (and
    from before, the files read first), nothing put for one that has no value, a comment after a
    value left out, and what's in single quotes left alone."""
    known = dict(before or {})
    found = {}
    for line in ENV_LINE.finditer(text):
        if line["single"] is not None:
            value = line["single"]
        else:
            written = COMMENT.sub("", line["plain"]).strip() if line["double"] is None else \
                ESCAPED.sub(lambda escape: ESCAPES.get(escape[1], escape[1]), line["double"])
            value = _text(written, known, lambda variable: "")
        known[line["name"]] = found[line["name"]] = value
    return found


def names(text: str) -> set[str]:
    """Every variable a text mentions, in a default too."""
    found = set()
    for part in parts(text):
        if isinstance(part, Variable):
            found |= {part.name} | names(part.other)
    return found
