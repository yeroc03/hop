"""merge: what was changed in one form of a stack, put into the stack a file has.

A .hop has no words for everything a compose file says (a memory limit, a workspace set by hand), and a .json has values
where the file has variables. So either one, written straight over a compose file's stack, would take out what
it never knew of. Three are compared instead, as git merges:

    there   the stack in the file
    was     what the other form says of that stack: printed as a .hop and compiled, or resolved
    now     what it says today

Where was and now agree nobody changed anything, and what's there stays, in its own words.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from hopper.spec import contract, folders
from hopper.spec.design import Design, fill, known_values

from .language.mistakes import Mistake
from .mounts import Known, places
from .yaml import process_line, steps_lines

NOTHING = object()                              # no such field


def merge(there: Design, was: Design, now: Design, values: Mapping[str, str]) -> tuple[Design, list[Mistake]]:
    """The stack that's there with what was changed, and what's worth knowing about it. values are its env files'."""
    here, before = ({item["name"]: item for item in stack.hoppers} for stack in (there, was))
    said: list[Mistake] = []
    known = {**known_values(there, values), **known_values(now, values)}
    hoppers = [hopper(here[item["name"]], before[item["name"]], item, known, said) if item["name"] in here and item["name"] in before
               else item for item in now.hoppers]
    kept = [item for item in there.hoppers if item["name"] not in before and all(item["name"] != one["name"] for one in hoppers)]
    loose = [folder for folder in there.unattached_folders if folder in now.unattached_folders or folder not in was.unattached_folders]
    return replace(there, name=now.name if now.name != was.name else there.name, hoppers=(*hoppers, *kept),
                   variables={**there.variables, **{name: default for name, default in now.variables.items()
                                                    if name not in there.variables or default != was.variables.get(name, default)}},
                   unattached_folders=(*loose, *(folder for folder in now.unattached_folders if folder not in (*loose, *was.unattached_folders)))), said


def fields(there: Any, was: Any, now: Any) -> Any:
    """One value of a hopper's item, or the fields of a part of it."""
    if now == was:
        return there
    if not all(isinstance(one, dict) for one in (there, was, now)):
        return now
    found = {key: fields(there.get(key, NOTHING), was.get(key, NOTHING), now.get(key, NOTHING)) for key in {**there, **now}}
    return {key: value for key, value in found.items() if value is not NOTHING}


def hopper(there: dict, was: dict, now: dict, known: Known, said: list[Mistake]) -> dict:
    found = fields(there, was, now)
    old, new, had = places(there, known), places(now, known), places(was, known)
    for variable, key, line in ((contract.PROCESS, "process", process_line), (contract.POSTPROCESS, "postprocess", steps_lines)):
        here, before, wanted = (line(one[key]) if one.get(key) else "" for one in (there, was, now))
        if wanted not in (before, here) and here not in (before, ""):
            said.append(Mistake("warning", f"#{now['name']}'s {variable} in the file, `{' '.join(here.split())}`, said something "
                                           "hop can't: this edit replaces all of it"))
    for key in ("output", "unprocessed"):
        as_it_was = {**{name: value for name, value in found.items() if name != key}, **({key: there[key]} if key in there else {})}
        if places(as_it_was, known).get(key) == new.get(key):
            found = as_it_was                               # the file's own words still say it
        elif now.get(key) and places(found, known).get(key) != new.get(key) and (had.get(key) == old.get(key) or now[key] != was.get(key)):
            found[key] = now[key]                           # it was beside the input (sorted), which has moved
    given = there.get("workspace")
    if given and found.get("workspace") == given and folders.is_absolute(given):
        return workspace(there, now, found, folders.share(fill(old.get("output", ""), known)), folders.share(fill(new.get("output", ""), known)),
                         folders.share(fill(given, known)), said)
    return found


def workspace(there: dict, now: dict, found: dict, left: str | None, output: str | None, share: str | None, said: list[Mistake]) -> dict:
    """hop has no words for a workspace. One set by hand stays, unless its hopper has left the share it's in:
    files move from it by being renamed."""
    if output in (left, share) or not now.get("input"):
        return found
    usual = folders.default_workspace(now["name"])
    if there["workspace"] == folders.beside(there["input"], usual):
        return {**found, "workspace": folders.beside(now["input"], usual)}
    said.append(Mistake("warning", f"#{now['name']}'s HOPPER_WORKSPACE, {there['workspace']}, was in the share it left: "
                                   "it has hopper's own again"))
    return {key: value for key, value in found.items() if key != "workspace"}


