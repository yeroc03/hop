"""The .hop language: a stack written in it, compiled to a .stack.
docs/language.md is the language itself.

    pdf.hop
       │ 1 tokens   words with a kind, a line and a column, quoted or not    tokens.py
       │ 2 parse    a tree: header, declarations, graph lines                 parse.py
       │ 3 names    every name resolved: bindings flattened, folders traced   names.py
       │ 4 facts    graph lines merged into facts about each hopper           facts.py
       ▼ 5 design   each hopper from its facts                                design.py
    pdf.stack

That's all of the compiler: any other form is made from the .stack. What's wrong with the stack is asked of it too,
and said in the .hop's words, at the line it's about (checks.py). The other way, a .stack as .hop, is printer.py.

An error (HopError) means there's no .stack. A problem means there is, and it won't work. Warnings and notes
never stop anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Mapping

from hopper.spec.design import Design

from .checks import check
from .design import design_of
from .facts import Facts, gather
from .mistakes import HopError, Mistake
from .names import Names, resolve
from .parse import parse
from .tokens import tokens

__all__ = ["Compiled", "HopError", "Mistake", "compile_hop", "looks_like_hop"]


@dataclass
class Compiled:
    design: Design                  # the .stack
    mistakes: list[Mistake]         # what's worth saying of the .hop itself
    names: Names
    facts: Facts

    def wrong(self, values: Mapping[str, str]) -> list[Mistake]:
        """Everything to be said, by line: of the .hop, and of the stack it is with these values, an env file's."""
        said = [*self.mistakes, *check(self.design, self.names, self.facts, values)]
        return sorted(said, key=lambda mistake: mistake.line or 0)


FIRST_LINE = re.compile(r"(stack|name)(?!\S)(?!\s*:)")      # name media, never name: media


def looks_like_hop(text: str) -> bool:
    """Whether text is a .hop file rather than a compose file: its first line
    that isn't blank or a comment is `stack NAME` or `name NAME`, which no compose
    file starts with (its own is `name: NAME`)."""
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("//"):
            return FIRST_LINE.match(line) is not None
    return False


def compile_hop(text: str, find_processor: Callable[[str], str | None] | None = None) -> Compiled:
    """A .hop file's text as a .stack. find_processor says whether a catalog of processors has a name (None: there's
    no catalog). Raises HopError."""
    program = parse(tokens(text))
    names = resolve(program, find_processor)
    facts = gather(program, names)
    designed = design_of(names, facts)
    return Compiled(designed.design, designed.mistakes, names, facts)
