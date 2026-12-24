"""The rules a stack's hoppers keep to, to work together, asked of its graph (hopper.spec.graph).

Each rule is a small function from a graph to the Problems it finds, and ``check`` asks them all.
They're about the group: one watcher to a folder, no circles, no pipe that nothing fills, every pipeline
in one share. That each hopper is one hopper would take is the .stack's reader's to say, and what
only the machine knows (is the folder there? can the disk reflink?) is `hopper check`'s.

They ask what checks.py asks of a compose file, in the same words. That one goes when a compose file
is read into a .stack too.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Callable, Iterator, Mapping

from hopper.spec import contract, folders, graph
from hopper.spec.design import FOLDERS, Design, fill, known_values
from hopper.spec.graph import OUTPUT, UNPROCESSED, Graph

from . import blueprint


@dataclass
class Problem:
    """Something that stops a stack from being deployed; or a warning, which doesn't."""
    message: str
    hoppers: list[str] = field(default_factory=list)    # the hoppers it's about, by name
    folder: str | None = None                           # the folder it's about, if it's one
    level: str = "problem"


def check(design: Design, values: Mapping[str, str]) -> list[Problem]:
    """Everything wrong with a stack, once values (an env file's) are in its folders and settings. What
    a hopper runs keeps its variables by name: a value could be a secret, and these are words to print."""
    known = known_values(design, values)
    items = tuple({**item, **{key: fill(item[key], known) for key in (*FOLDERS, "preprocess") if key in item}}
                  for item in design.hoppers)
    found = graph.to_graph(replace(design, hoppers=items), values)
    return [problem for rule in RULES for problem in rule(found)]


# -- what the rules ask ------------------------------------------------------------------------------

def watched(found: Graph) -> dict[str, list[str]]:
    """Every folder that's watched, and by whom."""
    return {folder: by for folder in folders_in(found) if (by := graph.watching(found, folder))}


def folders_in(found: Graph) -> list[str]:
    return [node for node, at in found.nodes(data=True) if at["kind"] == "folder"]


def feeding(found: Graph, folder: str) -> list[str]:
    """Who puts anything in a folder, what they made or what they couldn't place."""
    return list(dict.fromkeys(graph.filling(found, folder) + graph.setting_aside(found, folder)))


def is_split(folder: str | None) -> bool:
    """Whether a folder is the stack's own, that holds the folders between its hoppers."""
    return (folders.chain(folder) or ("", ""))[1] is None


def feeds_inside(found: Graph, name: str) -> bool:
    """Whether a hopper fills folders inside its output that others watch."""
    return sum(line["exit"] == OUTPUT for _, _, line in found.out_edges(graph.hopper_id(name), data=True)) > 1


def workspace(found: Graph, name: str) -> str:
    item = found.nodes[graph.hopper_id(name)]["hopper"]
    return folders.beside(graph.input_of(found, name) or "/", item.get("workspace") or folders.default_workspace(name))


# -- the rules ---------------------------------------------------------------------------------------

def inputs(found: Graph) -> Iterator[Problem]:
    """Each hopper watches a folder, given as an absolute path."""
    for name in graph.hoppers(found):
        folder = graph.input_of(found, name)
        if folder is None:
            yield Problem(f"{name} has no input folder: connect it, or give it one", [name])
        elif not folders.is_absolute(folder):
            yield Problem(f"{name}'s input must be an absolute path, not {folder}", [name], folder)


def one_watcher(found: Graph) -> Iterator[Problem]:
    """No folder is watched by two hoppers: each would take files from the other.
    A splitter fans one folder out to several instead."""
    for folder, by in watched(found).items():
        if len(by) > 1:
            yield Problem(f"{' and '.join(by)} all watch {folder}: only one hopper may watch a folder "
                          "(a splitter can fan it out)", by, folder)


def nested_watchers(found: Graph) -> Iterator[Problem]:
    """No watched folder is inside another: the outer hopper would take the inner one's files."""
    takers = watched(found)
    for inner in takers:
        for outer in map(str, PurePosixPath(inner).parents):
            if outer in takers:
                first, second = takers[outer][0], takers[inner][0]
                yield Problem(f"{second} watches {inner}, inside {first}'s input: {first} would take its files "
                              "first", [second, first], inner)


def circles(found: Graph) -> Iterator[Problem]:
    """No hopper feeds itself, directly or round a circle of hoppers: files would never leave."""
    for circle in graph.circles(found):
        yield Problem("files go round in a circle: " + " → ".join(circle + circle[:1]), circle)


def one_share(found: Graph) -> Iterator[Problem]:
    """A pipeline is in one share. Hoppers that are joined have a folder in common, so where it isn't,
    one hopper takes its files in one share and puts them in another: that's the one to look at.

    Its staging says whether that was meant. With reflink it can't work; with reflink-or-copy whoever
    wrote it may not know that files are copied in full; with copy they do.

    From its workspace on, a hopper moves files by renaming them, which never crosses a share. So
    its workspace, its output and its unprocessed folder are in one, whatever the staging."""
    for name in graph.hoppers(found):
        taken, output, aside = (path and folders.share(path) for path in (
            graph.input_of(found, name), graph.exit_of(found, name, OUTPUT), graph.exit_of(found, name, UNPROCESSED)))
        if not taken or not output:
            continue                                        # nobody can tell: a variable has no value
        apart: dict[str, list[str]] = {}
        for what, share in (("workspace", folders.share(workspace(found, name))), ("unprocessed folder", aside)):
            if share and share != output:
                apart.setdefault(share, []).append(what)
        if apart:
            where = " and its ".join(f"{' and '.join(what)} in {share}" for share, what in apart.items())
            yield Problem(f"{name}'s output is in the share {output}, and its {where}: files are renamed from its "
                          "workspace into its output or its unprocessed folder, so the three have to be in one share", [name])
        elif taken != output:
            crossing = f"{name} gets its files from the share {taken} and puts them in {output}"
            staging = found.nodes[graph.hopper_id(name)]["hopper"].get("preprocess", {}).get("staging")
            if staging == "reflink":
                yield Problem(f"{crossing}, and its staging is reflink, which can't go from one share to another: "
                              "make it reflink-or-copy, or copy", [name])
            elif staging != "copy":
                yield Problem(f"{crossing}: each may be copied in full, as a reflink can't go from one share to "
                              "another (staging copy says you know)", [name], level="warning")


def broken_pipes(found: Graph) -> Iterator[Problem]:
    """No hopper watches a pipe that nothing fills any more: what fed it was changed or
    removed, and the two have to be connected again."""
    for folder, by in watched(found).items():
        if not folders.chain(folder) or feeding(found, folder):
            continue
        taker, outer = folders.chain(folder)[1], str(PurePosixPath(folder).parent)
        splitters = [name for name in graph.filling(found, outer) if is_split(outer)] if taker and outer in found else []
        rule = f", or give {splitters[0]} a move rule into {taker}" if splitters else ""
        yield Problem(f"{by[0]} watches {folder}, which nothing fills any more: connect it to the hopper that should "
                      f"feed it{rule}", by, folder)


def hidden_folders(found: Graph) -> Iterator[Problem]:
    """Each hidden folder keeps to its own: .hopperstack/<stack> has this stack's pipes and nothing
    else, each watched by the hopper it's named after, and .hopper has the hoppers' workspaces,
    which no hopper watches or fills. A hopper sets aside into .hopperstack only to feed another."""
    for folder in folders_in(found):
        users = [*graph.watching(found, folder), *graph.filling(found, folder), *graph.setting_aside(found, folder)]
        if not users:
            continue
        stack = (folders.chain(folder) or (None,))[0]
        if folder.endswith(f"/{folders.STACK_FOLDER}"):
            yield Problem(f"{folder} holds the chain folders of every stack: a pipeline stays inside one stack", users, folder)
        elif stack and stack != found.graph["stack"]:
            yield Problem(f"{folder} is in the chain folders of stack {stack}, not {found.graph['stack']}: a pipeline "
                          "stays inside one stack", users, folder)
        elif stack and graph.watching(found, folder):
            yield from someone_elses_pipe(found, folder)
        elif not stack and folders.WORKSPACE_FOLDER in PurePosixPath(folder).parts:
            yield Problem(f"{folder} is inside .hopper, where hoppers keep their workspaces: use a folder of its own",
                          users, folder)
    for name in graph.hoppers(found):
        if graph.input_of(found, name) is None:
            continue
        aside = graph.exit_of(found, name, UNPROCESSED)
        for folder, what in ((aside, "sets files aside"), (workspace(found, name), "keeps its workspace")):
            if folders.chain(folder) and not (folder == aside and graph.watching(found, folder)):
                yield Problem(f"{name} {what} inside .hopperstack ({folder}), which holds only the folders between "
                              "hoppers", [name], folder)


def someone_elses_pipe(found: Graph, folder: str) -> Iterator[Problem]:
    """A pipe is watched by the hopper it's named after, whole."""
    watcher, taker = graph.watching(found, folder)[0], folders.chain(folder)[1]
    if taker is None:
        said = "which holds every folder between the stack's hoppers"
    elif taker != watcher:
        said = f"the folder that feeds a hopper called {taker}"
    elif PurePosixPath(folder).name != watcher:
        said = "only a part of the folder that feeds it"
    else:
        return
    feeders = " and ".join(feeding(found, folder)) or "its feeder"
    yield Problem(f"{watcher} watches {folder}, {said}: connect {feeders} to {watcher} again", [watcher], folder)


def splitters(found: Graph) -> Iterator[Problem]:
    """A splitter's rules put every file into a folder a hopper watches, never loose in its output,
    where no hopper would take it. A rule with no globs yet ("" matches nothing: written for you to
    fill in) places nothing. Another processor's own naming can't be read from here, so it can't
    have the stack's own folder for its output."""
    inside: dict[str, list[str]] = {}                       # each folder that watched ones are in, and what they're called
    for folder in sorted(watched(found)):
        inside.setdefault(str(PurePosixPath(folder).parent), []).append(PurePosixPath(folder).name)
    split = {graph.exit_of(found, name, OUTPUT) for name in graph.hoppers(found) if feeds_inside(found, name)}
    for name in graph.hoppers(found):
        output, command = graph.exit_of(found, name, OUTPUT), graph.runs(found, name)
        if command.source.kind != contract.STANDARD:
            if output and is_split(output):
                yield Problem(f"{name} runs {command.name.removeprefix('hopper-')}, which decides itself where files go, "
                              "and its output holds every folder between the stack's hoppers: give it a folder of its own",
                              [name])
            continue
        rules = blueprint.move_rules(command.arguments)
        for rule in rules:
            if rule.destination and rule.globs and not any(rule.globs):
                yield Problem(f"{name}'s rule into {rule.destination} has no globs yet, so it moves nothing: type "
                              "them in its form", [name])
        if output and (is_split(output) or output in split):
            yield from misplaced(name, output, rules, inside.get(output, []))


def misplaced(name: str, output: str, rules: list[blueprint.Rule], branches: list[str]) -> Iterator[Problem]:
    """The files a splitter puts in its output, and in none of its branches."""
    if not rules:
        yield Problem(f"{name} moves every file into {PurePosixPath(output).name} as it arrived, outside its branches, "
                      "where no hopper takes it: give it a rule into each branch", [name])
    for rule in rules:
        if rule.destination is None and rule.globs and not any(rule.globs):
            continue                                        # none: it places nothing
        where = rule.destination.split("/", 1)[0] if rule.destination else None
        if where is not None and blueprint.is_template(where):
            for branch in blueprint.chosen_branches(where) or []:       # another field: can't tell
                if branch not in branches:
                    yield Problem(f"{name}'s {where} chooses {branch}, which no hopper takes from "
                                  f"({', '.join(branches)}): add one, or choose from fewer", [name])
        elif where not in branches:
            placed = rule.destination or "where they arrived"
            yield Problem(f"{name} moves {' '.join(rule.globs) or 'every file left'} to {placed}, outside its branches "
                          f"({', '.join(branches)}), where no hopper takes them", [name])


RULES: tuple[Callable[[Graph], Iterator[Problem]], ...] = (
    inputs, one_watcher, nested_watchers, circles, one_share, broken_pipes, hidden_folders, splitters)
