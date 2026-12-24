"""Stage 1: a .hop file's text as tokens.

A loop over characters, not shlex: shlex loses which words were quoted (and
.hop needs to know, since braces and globs count only outside quotes), splits
2> and <MOVIES> apart, and knows nothing of // comments (hop-compiler.md).

What each token is comes from its first character:

    #name  $name  @name  +name     a hopper, folder, processor or step ("hopper" ...)
    ^name                          a preprocessor
    <NAME>                         a stack variable ("variable")
    (  )                           "open", "close"; an open straight after a
                                   name (no space) is attached: a binding
    =  >  2>  |  2|  ,             "equals", "fill", "aside", "pipe", "aside_pipe", "comma"
    1>  1|                         "fill" and "pipe" too: > and | with their number written
    ⋯                              "more": a reading's mark, never compiled
    anything else                  a "word": an argument, a glob, a keyword

Inside parentheses only names, parentheses and words are told apart, so
FileBot's --file-filter "minutes >= 3" or a glob with a comma in it are
arguments, never operators.

Statements end at a new line, or a ; (outside parentheses), and each end is
an "end" token. A line ending in |, 1| or 2| goes on to the next, and so does
anything inside parentheses. A comment is // and a space, to the end of the
line, or a whole line starting with //. The space tells it from a path
(//nas/share); an address (https://...) has its // inside a word. In
parentheses // is only text, since a command may have one of its own (jq's).

In a word, quotes ("..." or '...') keep spaces and operators as text and are
taken off; a {field} or [glob] is kept whole, spaces and all.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .mistakes import HopError, Mistake

SIGILS = {"#": "hopper", "$": "folder", "@": "processor", "+": "step", "^": "preprocessor"}
NAMED = tuple(SIGILS.values())
NAME_CHARACTERS = re.compile(r"[A-Za-z0-9_.-]")
VARIABLE_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
OPERATORS = {">": "fill", "|": "pipe", ",": "comma", "=": "equals"}
NUMBERED = {"1>": "fill", "1|": "pipe", "2>": "aside", "2|": "aside_pipe"}      # read whole, starting a word
CONTINUES = ("pipe", "aside_pipe")       # a line ending in one of these goes on to the next
MORE = "⋯"


@dataclass(frozen=True)
class Token:
    kind: str
    text: str               # a name without its sigil; a word without its quotes
    line: int
    column: int
    raw: str = ""           # as written
    quoted: bool = False    # a word with any part in quotes
    attached: bool = False  # an open straight after a name: name(...)


def tokens(text: str) -> list[Token]:
    """The file's tokens, every statement closed by an "end". Raises HopError
    at the first thing that can't be a token."""
    return Reader(text).run()


class Reader:
    def __init__(self, text: str):
        self.text = text
        self.at = 0
        self.line, self.column = 1, 1
        self.began = (0, 1, 1)              # where the token being read starts: at, line, column
        self.depth = 0                      # how many ( are open
        self.opened: list[Token] = []       # the ( still open, for the error if one never closes
        self.found: list[Token] = []
        self.last_end = -1                  # where the last token ended (attached opens)

    # -- moving through the text ----------------------------------------------------------

    def peek(self, ahead: int = 0) -> str:
        at = self.at + ahead
        return self.text[at] if at < len(self.text) else ""

    def take(self) -> str:
        char = self.text[self.at]
        self.at += 1
        if char == "\n":
            self.line, self.column = self.line + 1, 1
        else:
            self.column += 1
        return char

    def fail(self, message: str, line: int | None = None, column: int | None = None) -> HopError:
        """An error here, or where it's told."""
        return HopError([Mistake("error", message, line or self.line, column or self.column)])

    def add(self, kind: str, text: str | None = None, **more) -> None:
        """The token that ends here. Its text is what's written, unless it's told."""
        start, line, column = self.began
        raw = self.text[start:self.at]
        self.found.append(Token(kind, raw if text is None else text, line, column, raw, **more))
        self.last_end = self.at

    def end(self) -> None:
        """A statement ends here, unless nothing is open or the line goes on."""
        if self.found and self.found[-1].kind not in ("end", *CONTINUES):
            self.found.append(Token("end", "", self.line, self.column))

    # -- the loop ---------------------------------------------------------------------------

    def run(self) -> list[Token]:
        line_start = True
        while self.at < len(self.text):
            char = self.peek()
            if char == "\n":
                self.take()
                if self.depth == 0:
                    self.end()
                line_start = True
            elif char in " \t\r":
                self.take()
            elif self.at_comment(line_start):
                while self.peek() not in ("", "\n"):
                    self.take()
            else:
                line_start = False
                self.token()
        if self.opened:
            first = self.opened[-1]
            raise self.fail("this ( is never closed", first.line, first.column)
        if self.found and self.found[-1].kind in CONTINUES:
            last = self.found[-1]
            raise self.fail(f"the file ends after {last.raw}: a hopper goes after it", last.line, last.column)
        self.end()
        return self.found

    def at_comment(self, line_start: bool) -> bool:
        return self.depth == 0 and self.text.startswith("//", self.at) and (line_start or self.peek(2) in " \t\r\n")

    def token(self) -> None:
        self.began = (self.at, self.line, self.column)
        char = self.peek()
        if char == "(":
            previous = self.found[-1] if self.found else None
            attached = previous is not None and previous.kind in NAMED and self.last_end == self.at
            self.take()
            self.add("open", attached=attached)
            self.opened.append(self.found[-1])
            self.depth += 1
        elif char == ")":
            if not self.depth:
                raise self.fail("a ) with no ( before it")
            self.take()
            self.add("close")
            self.opened.pop()
            self.depth -= 1
        elif self.depth == 0 and char + self.peek(1) in NUMBERED:
            operator = self.take() + self.take()
            self.add(NUMBERED[operator])
        elif self.depth == 0 and char in OPERATORS:
            self.take()
            self.add(OPERATORS[char])
        elif self.depth == 0 and char == ";":
            self.take()
            self.end()
        elif self.depth == 0 and char == "<":
            self.variable()
        elif self.depth == 0 and char == MORE:
            self.take()
            self.add("more")
        elif char in SIGILS and NAME_CHARACTERS.match(self.peek(1)):
            self.name()
        elif char in SIGILS and self.depth == 0:
            raise self.fail(f"{char} is always followed by a name ({char}name)")
        else:
            self.word()

    # -- the kinds of token ---------------------------------------------------------------------

    def name(self) -> None:
        sigil = self.take()
        start = self.at
        while NAME_CHARACTERS.match(self.peek()):
            self.take()
        if self.delimits(self.peek()) or self.peek() == "=":
            self.add(SIGILS[sigil], self.text[start:self.at])
        elif self.depth:                        # an argument that starts like a name: a word
            self.at, self.line, self.column = self.began
            self.word()
        else:
            raise self.fail(f"a name is letters, digits, _, . and -, not {self.peek()!r}: to go "
                            f"inside a folder, bind it ($share(sorted))")

    def variable(self) -> None:
        _, line, column = self.began
        self.take()
        start = self.at
        while self.peek() and re.match(r"[A-Za-z0-9_]", self.peek()):
            self.take()
        name = self.text[start:self.at]
        if self.peek() != ">" or not name:
            raise self.fail("< starts a stack variable, <NAME>; a hopper's input is written "
                            "$folder > #hopper (lines read left to right)", line, column)
        self.take()
        if not VARIABLE_NAME.fullmatch(name):
            raise self.fail(f"a stack variable is upper case: <{name.upper()}>, not <{name}>", line, column)
        self.add("variable", name)

    def delimits(self, char: str) -> bool:
        """Whether a character ends a word here."""
        if char == "" or char in " \t\r\n()":
            return True
        return self.depth == 0 and (char in ">|,;" or char == MORE)

    def word(self) -> None:
        text, quoted = [], False
        while not self.delimits(self.peek()):
            char = self.peek()
            if char in "\"'":
                text.append(self.quoted(char))
                quoted = True
            elif char in "{[":
                text.append(self.bracketed())
            else:
                text.append(self.take())
        self.add("word", "".join(text), quoted=quoted)

    def quoted(self, quote: str) -> str:
        line, column = self.line, self.column
        self.take()
        text = []
        while True:
            char = self.peek()
            if char in ("", "\n"):
                raise self.fail(f"this {quote} is never closed (on its line)", line, column)
            self.take()
            if char == quote:
                return "".join(text)
            if quote == '"' and char == "\\" and self.peek() in ('"', "\\"):
                char = self.take()
            text.append(char)

    def bracketed(self) -> str:
        """A {field} or [glob] whole, nested ones too: spaces and parentheses in it are its own."""
        line, column = self.line, self.column
        closing = {"{": "}", "[": "]"}
        waiting = []
        text = []
        while True:
            char = self.peek()
            if char in ("", "\n"):
                raise self.fail(f"this {text[0]} is never closed (on its line)", line, column)
            self.take()
            text.append(char)
            if char in closing:
                waiting.append(closing[char])
            elif waiting and char == waiting[-1]:
                waiting.pop()
                if not waiting:
                    return "".join(text)
