"""What can be wrong with a .hop file, and how it's said.

Two kinds of mistake are kept apart:

    error     the file can't be read, or compose couldn't take what it says:
              nothing is built (HopError carries them)
    problem   the file reads, but the pipeline is wrong: the stack is written
              anyway, as the board saves a stack with problems, and Check and
              Deploy refuse it

and two that never stop anything:

    warning   probably not what was meant (overlapping globs, an unpinned processor)
    note      worth knowing (a hopper that will receive another's job folders)

Each is said the way compilers say them, at the line it's about:

    pdf.hop:19:9: error: #pdfs is never declared
"""
from __future__ import annotations

from dataclasses import dataclass

LEVELS = ("error", "problem", "warning", "note")


@dataclass
class Mistake:
    level: str              # one of LEVELS
    message: str
    line: int | None = None
    column: int | None = None

    def said(self, file: str) -> str:
        where = file
        if self.line is not None:
            where += f":{self.line}"
            if self.column is not None:
                where += f":{self.column}"
        return f"{where}: {self.level}: {self.message}"


class HopError(Exception):
    """The file can't be built. Holds every error found before giving up."""

    def __init__(self, errors: list[Mistake]):
        self.errors = errors
        super().__init__("; ".join(error.message for error in errors))


def error(message: str, line: int | None, column: int | None = None) -> HopError:
    """One error, ready to raise."""
    return HopError([Mistake("error", message, line, column)])


def error_at(message: str, token) -> HopError:
    """An error at a token, or anything else with a line and a column."""
    return error(message, token.line, token.column)
