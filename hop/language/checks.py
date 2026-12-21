"""Stage 6: the checks, cited by .hop line.

hopper-yard's own checks (checks.check_stack) run as they are, on a resolved
copy of the stack: every ${NAME} filled in from the env files, as compose will
fill them, so a share spelled two ways (${BOOKS:-/volume2/books} and
/volume2/books) is one share. Their messages are then put in .hop's words: a
folder's path becomes its $name, and each problem is cited at the line of the
hopper (or folder) it's about.

Then .hop's own checks, which only a .hop can know:

    overlapping globs           a warning: a later glob a former one takes first
    a processor not pinned         a warning: it runs whatever its branch holds
    taking from a set-aside     a note: it will receive another hopper's job
    folder                      folders and why.txt notes as files

(A glob line outside its hopper's output, and fields or globs on a hopper that
doesn't run @move, are found while building: build.py.)
"""
from __future__ import annotations

import copy
import re
from fnmatch import fnmatchcase
from pathlib import Path

from .. import checks
from ..model import Mount, Stack
from .facts import Facts
from .mistakes import Mistake
from .names import Names

VARIABLE = re.compile(r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:(?P<how>:?[-?])(?P<default>[^}]*))?\}")


def check(stack: Stack, names: Names, facts: Facts, values: dict[str, str]) -> list[Mistake]:
    sources = SourceMap(names, facts, values)
    found = [Mistake("problem", sources.words(problem.message), sources.line(problem))
             for problem in checks.check_stack(resolved_copy(stack, values))]
    return found + overlapping_globs(facts) + unpinned(names, facts) + taking_leftovers(facts)


# -- the stack as compose will run it -----------------------------------------------------------

def read_values(paths: list[Path]) -> dict[str, str]:
    """NAME=value from env files, later files winning, as compose takes
    several --env-file. Used only to fill in paths for the checks."""
    values: dict[str, str] = {}
    for path in paths:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.removeprefix("export ").partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == "'":
                value = value[1:-1]
            elif len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\").replace("$$", "$")
            values[name.strip()] = value
    return values


def fill_in(text: str | None, values: dict[str, str]) -> str | None:
    """${NAME:-default} and ${NAME:?} filled in, as compose would."""
    if text is None:
        return None

    def one(match: re.Match) -> str:
        value = values.get(match["name"])
        how = match["how"] or ""
        if how in (":-", "-"):
            if value is None or (how == ":-" and value == ""):
                return match["default"]
            return value
        return value if value else match.group(0)

    return VARIABLE.sub(one, text)


def resolved_copy(stack: Stack, values: dict[str, str]) -> Stack:
    resolved = copy.deepcopy(stack)
    for hopper in resolved.hoppers:
        for setting in ("input", "output", "unprocessed", "workspace"):
            setattr(hopper, setting, fill_in(getattr(hopper, setting), values))
        hopper.mounts = [Mount(fill_in(m.source, values), fill_in(m.target, values)) for m in hopper.mounts]
    return resolved


# -- problems in .hop's words -------------------------------------------------------------------

class SourceMap:
    """Where each hopper and folder is in the .hop file, and what its paths look like."""

    def __init__(self, names: Names, facts: Facts, values: dict[str, str]):
        self.hoppers = {name: (plan.lines[0] if plan.lines else plan.hopper.line)
                        for name, plan in facts.plans.items()}
        self.paths: dict[str, tuple[str, int]] = {}
        for folder in names.folders.values():
            for path in (fill_in(folder.path, values), folder.path):
                self.paths.setdefault(path, (folder.name, folder.line))

    def line(self, problem: checks.Problem) -> int | None:
        for name in problem.hoppers:
            if name in self.hoppers:
                return self.hoppers[name]
        if problem.folder in self.paths:
            return self.paths[problem.folder][1]
        return None

    def words(self, message: str) -> str:
        """A message with each named folder's path as its $name."""
        for path in sorted(self.paths, key=len, reverse=True):
            name = self.paths[path][0]
            message = re.sub(re.escape(path) + r"(?![\w./-])", lambda _: f"${name}", message)
        return message


# -- .hop's own -----------------------------------------------------------------------------------

def overlapping_globs(facts: Facts) -> list[Mistake]:
    """A glob a former rule's glob takes first can never match (the first match wins)."""
    found = []
    for plan in facts.plans.values():
        if plan.hopper.processor.kind != "move":
            continue
        for later_index, later in enumerate(plan.rules):
            for glob in later.globs:
                for former in plan.rules[:later_index]:
                    taking = next((g for g in former.globs if fnmatchcase(glob, g)), None)
                    if taking is not None:
                        found.append(Mistake("warning", f"#{plan.name}'s {glob} can't match anything: "
                                                        f"{taking} on line {former.line} takes those files "
                                                        "first (the first match wins)", later.line))
                        break
                else:
                    continue
                break
    return found


def unpinned(names: Names, facts: Facts) -> list[Mistake]:
    """Each processor from git that isn't pinned to a tag, once."""
    found, seen = [], set()
    for plan in facts.plans.values():
        processor = plan.hopper.processor
        if processor.kind != "repo" or processor.pinned or processor.source in seen:
            continue
        seen.add(processor.source)
        found.append(Mistake("warning", f"@{processor.origin} isn't pinned: its hoppers run whatever its default "
                                        "branch holds when they start (pin it with :tag)", processor.line))
    return found


def taking_leftovers(facts: Facts) -> list[Mistake]:
    """A hopper watching a folder another sets aside into will receive that
    hopper's job folders (tv-0017/...) and their why.txt notes as files."""
    found = []
    plans = list(facts.plans.values())
    for taker in plans:
        if taker.input is None:
            continue
        for other in plans:
            if other is not taker and other.aside is not None and other.aside.path == taker.input.path:
                found.append(Mistake(
                    "note", f"#{taker.name} watches ${taker.input.name}, where #{other.name} sets aside: it "
                            f"will receive #{other.name}'s job folders and their why.txt notes as files "
                            "(a picky processor sets them aside; a catch-all, @move(*), places them with its "
                            "results)",
                    taker.said_at.get("input")))
    return found
