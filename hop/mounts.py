"""mounts: what a hopper's container has to see of the disk, worked out from its folders.

A hopper renames files between its folders, and a rename stays inside one mount. So it mounts the share they're
in once, whole, and at its own path, since a processor hands paths on to other containers. A .stack says nothing
of it: it follows (``mounts``). A compose file does, and can have it wrong (``problems``).
"""
from __future__ import annotations

import os.path
import re
from pathlib import PurePosixPath
from typing import Any, Iterator, Mapping

from hopper.spec import contract, design, folders
from hopper.spec.design import fill

from .blueprint import DOCKER_SOCKET
from .rules import Problem

Known = Mapping[str, str | None]                # each variable's value, None when it has none
SYNOLOGY = re.compile(r"/volume\d+/")


def places(item: Mapping[str, Any], known: Known) -> dict[str, str]:
    """A hopper's folders, by their fields in its item: what's left to hopper too, and each a whole path, in the
    .stack's words. One that's beside an input nobody has given, or knows the value of, isn't there."""
    watched = item.get("input")
    found = {"input": watched, **{key: item.get(key) or usual for key, usual in (
        ("output", folders.OUTPUT), ("unprocessed", folders.UNPROCESSED), ("workspace", folders.default_workspace(item["name"])))}}
    if watched and design.VARIABLE.fullmatch(watched):          # all of it is a variable: only its value has a parent
        watched = known.get(watched[2:-1])
    return {key: folder if folders.is_absolute(folder) or key == "input" else folders.beside(watched, folder)
            for key, folder in found.items() if folder and (watched or folders.is_absolute(folder))}


def code_of(item: Mapping[str, Any]) -> list[str]:
    """The folders a hopper's own code is in, code that's being worked on."""
    return [one["location"] for one in (item.get("process", {}), *item.get("postprocess", []))
            if one.get("kind") == contract.PATH and folders.is_absolute(one["location"])]       # not a command hopper can't read


def is_in(path: str, outer: str, known: Known) -> bool:
    return PurePosixPath(fill(path, known)).is_relative_to(PurePosixPath(fill(outer, known)))


def mounts(item: Mapping[str, Any], known: Known) -> list[str]:
    """What a hopper mounts, in the .stack's words (${BOOKS}): the shares its folders are in, and code outside them."""
    found: list[str] = []
    for path in places(item, known).values():
        add(found, share_of(path, known), known)
    for share in {folders.share(fill(one, known)) for one in found} - {None}:      # two folders of one share: all of it
        parts = [one for one in found if folders.share(fill(one, known)) == share]
        if len(parts) > 1:
            add(found, os.path.commonpath([fill(one, known) for one in parts]), known)
    for path in code_of(item):
        add(found, path, known)
    return found


def add(found: list[str], path: str, known: Known) -> None:
    """One more to mount, unless it's inside one that's there. It takes the place of any inside it."""
    if any(is_in(path, one, known) for one in found):
        return
    inside = [one for one in found if is_in(one, path, known)]
    found[:] = [path if inside and one == inside[0] else one for one in found if one not in inside[1:]] + ([] if inside else [path])


def share_of(path: str, known: Known) -> str:
    """The share a folder is in, in the folder's own words. On a Synology its path says. One that begins with a
    variable is in what that stands for. Of any other all that's known is the folder it's in."""
    start = design.VARIABLE.match(path)
    if start is None:
        return folders.share(path) if SYNOLOGY.match(path) else str(PurePosixPath(path).parent)
    value = known.get(start[1]) or ""
    inside_one = SYNOLOGY.match(value) and folders.share(value) != str(PurePosixPath(value))
    return folders.share(value) if inside_one else start[0]


# -- what a compose file has wrong ---------------------------------------------------------------------

def problems(item: Mapping[str, Any], volumes: list[tuple[str, str]], known: Known) -> Iterator[Problem]:
    """What's wrong with what a hopper's service mounts: its volumes, each a (source, target)."""
    if not item.get("input"):
        return
    name, where = item["name"], {key: fill(path, known) for key, path in places(item, known).items()}
    own = []
    for source, target in (tuple(fill(path, known).rstrip("/") for path in volume) for volume in volumes):
        if source == target and target != DOCKER_SOCKET:
            own.append(target)
        elif source and not target.startswith("/run/") and any(is_in(path, target, {}) for path in where.values()):
            yield Problem(f"{name} mounts {source} at {target}: mount each share at its own path ({source}:{source}) "
                          "and use that path in its settings", [name])
            return
    if not own:
        yield Problem(f"{name} mounts no share", [name])
        return
    within = {key: max((one for one in own if is_in(path, one, {})), key=len, default=None) for key, path in where.items()}
    outside = [where[key] for key, mount in within.items() if mount is None and key != "workspace"]
    for path in dict.fromkeys(outside):
        yield Problem(f"{name}'s folder {path} is in no share it mounts", [name], path)
    renamed = {key: path for key, path in where.items() if key != "input"}
    if outside or len({folders.share(path) for path in renamed.values()}) > 1:         # rules.one_share says that
        return
    for key, what in (("unprocessed", "unprocessed folder"), ("workspace", "workspace")):
        if within.get(key) not in (None, within.get("output")):
            yield Problem(f"{name}'s output is in the mount {within['output']}, and its {what} in {within[key]}: files are renamed "
                          "from its workspace into its output or its unprocessed folder, and a rename stays inside one mount: "
                          "mount the share once, whole", [name])
