"""Drawing: a stack as a Mermaid diagram, which GitHub, Gitea and many editors draw where they
find one in a page of Markdown. It's the stack's graph (hopper.spec.graph), walked:

    [\\ a hopper /]       with what it runs under its name
    [( a folder )]       a folder between two hoppers isn't drawn, only the line
    -->                  where files go
    -.->                 where the ones that couldn't be placed go
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Mapping

from hopper.spec import contract, folders, graph
from hopper.spec.design import Design
from hopper.spec.graph import UNPROCESSED, Graph

from .language.checks import resolved_copy
from .model import Hopper, Stack

# What would end a label or be read as something else in it: quotes, HTML, Mermaid's own #42; and,
# at the start, what Markdown takes for a list ("* and more").
MARKS = re.compile(r"""["<>&#`]|^[-+*](?=\s|$)|^\d(?=\d*[.)]\s)""")


def mermaid(found: Graph) -> str:
    """A stack's graph as a Mermaid flowchart."""
    places = [node for node, at in found.nodes(data=True) if at["kind"] == "folder" and folders.chain(node) is None]
    called = {place: f"f{number}" for number, place in enumerate(places, 1)}
    called |= {graph.hopper_id(name): f"h{number}" for number, name in enumerate(graph.hoppers(found), 1)}

    lines = ["flowchart LR"]
    lines += [f"  {called[place]}[({quoted(name)})]" for place, name in _short(places).items()]
    for name in graph.hoppers(found):
        label = quoted(name)[:-1] + "<br>" + quoted(graph.runs(found, name).name)[1:]
        lines.append(f"  {called[graph.hopper_id(name)]}[\\{label}/]")
    for place in places:
        lines += [f"  {called[place]} --> {called[taker]}" for taker in found.successors(place)]
    for name in graph.hoppers(found):
        ways = found.out_edges(graph.hopper_id(name), data=True)
        for me, folder, line in sorted(ways, key=lambda way: way[2]["exit"] == UNPROCESSED):    # those last
            arrow = "-.->" if line["exit"] == UNPROCESSED else \
                f"-- {quoted(' '.join(line['files']))} -->" if line.get("files") else "-->"
            ends = [folder] if folder in called else found.successors(folder)       # straight to who takes from it
            lines += [f"  {called[me]} {arrow} {called[end]}" for end in ends]
    return "\n".join(lines) + "\n"


def quoted(text: str) -> str:
    """Text as a label, whatever is in it."""
    return '"' + MARKS.sub(lambda mark: f"#{ord(mark.group())};", " ".join(text.split())) + '"'


def _short(paths: list[str]) -> dict[str, str]:
    """What to call each folder: movies/_download, or all of its path when two end alike."""
    names = {path: "/".join(PurePosixPath(path).parts[-2:]).replace("//", "/") for path in paths}
    return {path: name if list(names.values()).count(name) == 1 else path for path, name in names.items()}


# -- until a compose file is read into a .stack ------------------------------------------------------

def of_compose(stack: Stack, values: Mapping[str, str]) -> Graph:
    """The graph of a compose file's stack, good enough to draw: each hopper's folders and what it runs.
    values fill in its folders; one that has none stays as it's written."""
    stack = resolved_copy(stack, dict(values))
    return graph.to_graph(Design(stack.name or "", tuple(map(_item, stack.hoppers))))


def _item(hopper: Hopper) -> dict:
    command = hopper.command
    if command is None:                                     # hopper would refuse it: drawn by its first word
        runs = {"kind": contract.PATH, "location": (hopper.process or "?").split()[0]}
    else:
        kind = command.source.kind
        runs = {"kind": kind, "name" if kind == contract.STANDARD else "location": str(command.source),
                "arguments": list(command.arguments)}
    places = {"input": hopper.input_folder, "output": hopper.output_folder, "unprocessed": hopper.unprocessed_folder}
    return {"name": hopper.label, "process": runs, **{key: str(path) for key, path in places.items() if path}}
