"""Drawing: how a stack's hoppers join, for other programs to draw or to look at.

``graph`` is the stack as data: its hoppers, the links between them, and the folders
they use. Nothing else in a stack says how it's joined up: it's worked out from the
hoppers' folders and move's rules (``hopper.spec.graph``), as hopper-yard's board is.

``mermaid`` is that as a Mermaid diagram, which GitHub, Gitea and many editors draw where
they find it in a page of Markdown:

    [\\ a hopper /]       with what it runs under its name
    [( a folder )]       a folder between two hoppers isn't drawn, only the line
    -->                  where files go
    -.->                 where the ones that couldn't be placed go
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Mapping

from hopper.spec import folders, move
from hopper.spec.old_graph import tidy

from .language.checks import resolved_copy
from .model import Hopper, Stack

GRAPH = 1                               # this form's version, which also tells it from a stack


def graph(stack: Stack, values: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The stack's hoppers, links and folders, ready for JSON. values fill in the compose
    variables in its folders; one that has none stays as it's written."""
    stack = resolved_copy(stack, dict(values or {}))
    hoppers = {hopper.label: hopper for hopper in stack.hoppers}
    found = stack.graph()
    return {
        "graph": GRAPH,
        "stack": stack.name,
        "hoppers": [{"name": name, "runs": _runs(hopper), "input": _text(hopper.input_folder),
                     "output": _text(hopper.output_folder), "unprocessed": _text(hopper.unprocessed_folder)}
                    for name, hopper in hoppers.items()],
        "links": [{"from": edge.feeder, "to": edge.taker, "kind": edge.kind,
                   "folder": tidy(str(hoppers[edge.taker].input_folder)),
                   **({"files": _files(hoppers[edge.feeder], edge.within)} if edge.within else {})}
                  for edge in found.edges],
        "folders": [{"path": folder.path, "watched_by": folder.watched_by, "filled_by": folder.filled_by,
                     "set_aside_by": folder.set_aside_by} for folder in found.folders.values()],
    }


def _text(path: PurePosixPath | None) -> str | None:
    return str(path) if path else None


def _runs(hopper: Hopper) -> str:
    """What it runs, in a word: move, filebot."""
    command = hopper.command
    return command.name if command else (hopper.process or "?").split()[0]


def _files(feeder: Hopper, branch: str) -> list[str]:
    """Which files a splitter puts in one of its folders: its rules' globs. All of them (*) for
    a rule without any; none known for a processor that isn't move."""
    if feeder.runs not in ("built-in", "unchosen"):
        return []
    found = []
    for rule in move.rules(feeder.arguments):
        if move.reaches([*rule.globs, rule.destination or move.DEFAULT_TEMPLATE], branch):
            found += [glob for glob in rule.globs or ["*"] if glob not in found]
    return found


# -- the diagram ---------------------------------------------------------------------------------

# What would end a label or be read as something else in it: quotes, HTML, Mermaid's own #42; and,
# at the start, what Markdown takes for a list ("* and more").
MARKS = re.compile(r"""["<>&#`]|^[-+*](?=\s|$)|^\d(?=\d*[.)]\s)""")


def quoted(text: str) -> str:
    """Text as a label, whatever is in it."""
    return '"' + MARKS.sub(lambda mark: f"#{ord(mark.group())};", " ".join(text.split())) + '"'


def mermaid(found: Mapping[str, Any]) -> str:
    """A graph (``graph``'s) as a Mermaid flowchart."""
    hoppers = {hopper["name"]: f"h{number}" for number, hopper in enumerate(found["hoppers"], 1)}
    drawn = [folder for folder in found["folders"] if folders.chain(folder["path"]) is None]
    places = {folder["path"]: f"f{number}" for number, folder in enumerate(drawn, 1)}
    names = _short([folder["path"] for folder in drawn])

    lines = ["flowchart LR"]
    lines += [f"  {places[path]}[({quoted(name)})]" for path, name in names.items()]
    lines += [f"  {hoppers[hopper['name']]}[\\{quoted(hopper['name'])[:-1]}<br>{quoted(hopper['runs'])[1:]}/]"
              for hopper in found["hoppers"]]
    for folder in drawn:
        lines += [f"  {places[folder['path']]} --> {hoppers[name]}" for name in folder["watched_by"]]
    for hopper in found["hoppers"]:
        me = hoppers[hopper["name"]]
        for link in found["links"]:
            if link["from"] != hopper["name"] or link["folder"] in places:
                continue                                    # a folder that's drawn has lines of its own
            line = "-.->" if link["kind"] == "unprocessed" else "-->"
            files = f"-- {quoted(' '.join(link['files']))} -->" if link.get("files") else line
            lines.append(f"  {me} {files} {hoppers[link['to']]}")
        for folder in drawn:
            inside = folder["path"] != hopper["output"]
            if hopper["name"] in folder["filled_by"]:
                files = next((link["files"] for link in found["links"] if inside and link["from"] == hopper["name"]
                              and link["folder"] == folder["path"] and link.get("files")), None)
                lines.append(f"  {me} " + (f"-- {quoted(' '.join(files))} -->" if files else "-->")
                             + f" {places[folder['path']]}")
            if hopper["name"] in folder["set_aside_by"]:
                lines.append(f"  {me} -.-> {places[folder['path']]}")
    return "\n".join(lines) + "\n"


def _short(paths: list[str]) -> dict[str, str]:
    """What to call each folder: movies/_download, or all of its path when two end alike."""
    names = {path: "/".join(PurePosixPath(path).parts[-2:]).replace("//", "/") for path in paths}
    return {path: name if list(names.values()).count(name) == 1 else path for path, name in names.items()}
