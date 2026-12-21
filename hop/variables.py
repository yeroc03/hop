"""Variables: the ${NAMES} in a compose file, as compose reads them.

    ${NAME}  $NAME           its value
    ${NAME:-default}         or this, when it's unset or empty (${NAME-default}: unset only)
    ${NAME:?message}         it has to have one (${NAME?message}: it has to be set)
    ${NAME:+other}           this instead, when it has one
    $$                       a dollar sign

A default can hold variables of its own. ``fill`` gives the text compose would use.
``refer`` is for a text that will be passed around: a variable that has a value keeps its
name there, since nobody can tell from outside which ones are secrets.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator, Mapping

START = re.compile(r"\$(?:(?P<dollar>\$)|(?P<bare>[A-Za-z_][A-Za-z0-9_]*)|\{(?P<name>[A-Za-z_][A-Za-z0-9_]*))")
HOW = re.compile(r":?[-?+]")


class Unset(Exception):
    """A variable that needs a value and has none."""

    def __init__(self, name: str):
        super().__init__(f"{name} has no value")
        self.name = name


@dataclass(frozen=True)
class Variable:
    name: str
    how: str = ""               # "", or :- - :? ? :+ +
    other: str = ""             # the default, the message, or what's there instead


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
    return _text(text, values, lambda variable: values[variable.name], missing)


def refer(text: str, values: Mapping[str, str]) -> str:
    """The text with each variable by its name, ${NAME}, whatever its value. Only a default that
    would be used is written out: it's in the file for all to see."""
    def name(variable: Variable) -> str:
        return f"${{{variable.name}}}"
    return _text(text, values, name, name)


def _text(text: str, values: Mapping[str, str], known: Callable[[Variable], str],
          missing: Callable[[Variable], str]) -> str:
    found = []
    for part in parts(text):
        if isinstance(part, str):
            found.append(part)
            continue
        value = values.get(part.name)
        has = bool(value) if part.how.startswith(":") else value is not None
        if part.how.endswith("+"):
            found.append(_text(part.other, values, known, missing) if has else "")
        elif has:
            found.append(known(part))
        elif part.how.endswith("-"):
            found.append(_text(part.other, values, known, missing))
        else:
            found.append(missing(part))
    return "".join(found)


def names(text: str) -> set[str]:
    """Every variable a text mentions, in a default too."""
    found = set()
    for part in parts(text):
        if isinstance(part, Variable):
            found |= {part.name} | names(part.other)
    return found
