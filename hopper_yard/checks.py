"""What the board checks on every edit: the rules that let a stack's hoppers
work together.

Each check is a small function from a Stack to a list of Problems, and
check_stack runs them all. These are the group's rules (one watcher per
folder, no circles, broken pipes ...). Whether one hopper's own settings are
right is hopper's to say: on Check, hopper-yard will ask `hopper check` in the
hopper image (design rule 3), which isn't done here yet.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import blueprint
from .compose import project_name_problem
from .model import YARD_FOLDER, Stack, is_aside_pipe


@dataclass
class Problem:
    """Something that stops a stack from being deployed."""
    message: str
    hoppers: list[str] = field(default_factory=list)    # the hoppers to mark on the board
    folder: str | None = None                           # the folder to mark, if it's about one


def check_stack(stack: Stack) -> list[Problem]:
    """Every problem in the stack, from every check."""
    problems: list[Problem] = []
    for check in CHECKS:
        problems += check(stack)
    return problems


def stack_name(stack: Stack) -> list[Problem]:
    problem = project_name_problem(stack.name)
    return [Problem(problem)] if problem else []


def hopper_names(stack: Stack) -> list[Problem]:
    """Each hopper has a name hopper accepts, and no two share one (their jobs,
    workspaces and data folders are named after it)."""
    problems = []
    seen: list[str] = []
    for hopper in stack.hoppers:
        problem = blueprint.name_problem(hopper.name)
        if problem:
            problems.append(Problem(f"service {hopper.service}: {problem}", [hopper.label]))
        elif hopper.name in seen:
            problems.append(Problem(f"two hoppers are called {hopper.name}", [hopper.name]))
        seen.append(hopper.name)
    return problems


def inputs(stack: Stack) -> list[Problem]:
    """Each hopper watches a folder, given as an absolute path."""
    problems = []
    for hopper in stack.hoppers:
        if hopper.input is None:
            problems.append(Problem(f"{hopper.label} has no input folder: connect it, or give it one",
                                    [hopper.label]))
        elif not blueprint.is_absolute(hopper.input):
            problems.append(Problem(f"{hopper.label}'s input must be an absolute path, not {hopper.input}",
                                    [hopper.label], hopper.input))
    return problems


def one_watcher(stack: Stack) -> list[Problem]:
    """No folder is watched by two hoppers: each would take files from the other.
    A splitter hopper fans one folder out to several instead."""
    return [Problem(f"{' and '.join(folder.watched_by)} all watch {folder.path}: "
                    "only one hopper may watch a folder (a splitter can fan it out)",
                    list(folder.watched_by), str(folder.path))
            for folder in stack.folders().values() if len(folder.watched_by) > 1]


def nested_watchers(stack: Stack) -> list[Problem]:
    """No watched folder is inside another: the outer hopper would take the inner one's files."""
    watched = [folder for folder in stack.folders().values() if folder.watched_by]
    problems = []
    for outer in watched:
        for inner in watched:
            if inner is not outer and inner.path.is_relative_to(outer.path):
                problems.append(Problem(
                    f"{inner.watched_by[0]} watches {inner.path}, inside {outer.watched_by[0]}'s "
                    f"input: {outer.watched_by[0]} would take its files first",
                    [inner.watched_by[0], outer.watched_by[0]], str(inner.path)))
    return problems


def circles(stack: Stack) -> list[Problem]:
    """No hopper feeds itself, directly or round a circle of hoppers: files would never leave."""
    feeds: dict[str, list[str]] = {hopper.label: [] for hopper in stack.hoppers}
    for folder in stack.folders().values():
        for feeder in folder.filled_by + folder.set_aside_by:
            for taker in folder.watched_by:
                if taker not in feeds.setdefault(feeder, []):
                    feeds[feeder].append(taker)

    problems, reported = [], set()
    for start in feeds:
        for circle in _circles_from(start, feeds):
            if frozenset(circle) not in reported:
                reported.add(frozenset(circle))
                problems.append(Problem("files go round in a circle: " + " → ".join(circle + [circle[0]]),
                                        circle))
    return problems


def _circles_from(start: str, feeds: dict[str, list[str]]) -> list[list[str]]:
    """Every path from start that comes back to start, without passing through it twice."""
    found, path = [], [start]

    def walk(name):
        for taker in feeds.get(name, []):
            if taker == start:
                found.append(list(path))
            elif taker not in path:
                path.append(taker)
                walk(taker)
                path.pop()

    walk(start)
    return found


def own_path(stack: Stack) -> list[Problem]:
    """Each share is mounted at its own path (/volume2/movies:/volume2/movies):
    processors hand job folders' paths to tool containers, which Docker reads on
    the NAS, and deploy makes a hopper's folders only inside such a share. A
    share mounted under another name (/volume2/movies:/movies) is said so here,
    before deploying, rather than as "no share"."""
    problems = []
    for hopper in stack.hoppers:
        folders = [f for f in (hopper.input_folder, hopper.output_folder, hopper.unprocessed_folder) if f]
        for mount in hopper.mounts:
            if not mount.source or mount.source == mount.target or mount.target.startswith("/run/"):
                continue
            inside = PurePosixPath(mount.target)
            if any(folder == inside or folder.is_relative_to(inside) for folder in folders):
                problems.append(Problem(
                    f"{hopper.label} mounts {mount.source} at {mount.target}: mount each share at its "
                    f"own path ({mount.source}:{mount.source}) and use that path in its settings",
                    [hopper.label]))
    return problems


def one_share(stack: Stack) -> list[Problem]:
    """A hopper's three folders are in one share it mounts: hopper moves files
    by rename, and a rename can't cross from one share (a subvolume) to another."""
    problems = []
    for hopper in stack.hoppers:
        if hopper.input is None or own_path(Stack(hoppers=[hopper])):
            continue                                    # own_path says it better
        if not hopper.shares:
            problems.append(Problem(f"{hopper.label} mounts no share", [hopper.label]))
            continue
        folders = [hopper.input_folder, hopper.output_folder, hopper.unprocessed_folder]
        shares = [hopper.share_of(folder) for folder in folders]
        outside = [folder for folder, share in zip(folders, shares) if share is None]
        for folder in outside:
            problems.append(Problem(f"{hopper.label}'s folder {folder} is in no share it mounts",
                                    [hopper.label], str(folder)))
        names = sorted({share.name for share in shares if share is not None})
        if not outside and len(names) > 1:
            problems.append(Problem(f"{hopper.label}'s folders span shares ({', '.join(names)}): "
                                    "files move by rename, which can't cross shares", [hopper.label]))
    return problems


def broken_pipes(stack: Stack) -> list[Problem]:
    """No hopper watches a chain folder that nothing fills any more: what fed
    it was changed or removed, and the two have to be connected again."""
    return [Problem(f"{folder.watched_by[0]} watches {folder.path}, which nothing fills any more: "
                    "connect it to the hopper that should feed it",
                    list(folder.watched_by), str(folder.path))
            for folder in stack.folders().values()
            if folder.is_chain_folder and folder.watched_by and not (folder.filled_by or folder.set_aside_by)]


def namespaces(stack: Stack) -> list[Problem]:
    """Each hidden folder keeps to its own: .hopperyard/<stack> holds this
    stack's chain folders and nothing else, and .hopper holds hoppers'
    workspaces, which no hopper watches or fills. A hopper sets aside into the
    yard only through an aside pipe (.hopperyard/<stack>/aside/<watcher>)."""
    problems = []
    for folder in stack.folders().values():
        users = folder.watched_by + folder.filled_by + folder.set_aside_by
        if folder.is_chain_folder and folder.stack != stack.name:
            problems.append(Problem(f"{folder.path} is in the chain folders of stack "
                                    f"{folder.stack}, not {stack.name}: a pipeline stays inside "
                                    "one stack", users, str(folder.path)))
        elif blueprint.WORKSPACE_FOLDER in folder.path.parts:
            problems.append(Problem(f"{folder.path} is inside .hopper, where hoppers keep their "
                                    "workspaces: use a folder of its own", users, str(folder.path)))
    for hopper in stack.hoppers:
        if hopper.input is None:
            continue
        uses = hopper.uses()
        for setting, what in ((blueprint.UNPROCESSED, "sets files aside"),
                              (blueprint.WORKSPACE, "keeps its workspace")):
            folder = PurePosixPath(uses[setting])
            if setting == blueprint.UNPROCESSED and is_aside_pipe(folder):
                continue                    # its leftovers feed another hopper (.hop's 2|)
            if YARD_FOLDER in folder.parts:
                problems.append(Problem(f"{hopper.label} {what} inside .hopperyard ({uses[setting]}), "
                                        "which holds only the folders between hoppers",
                                        [hopper.label], uses[setting]))
    return problems


def move_rules(stack: Stack) -> list[Problem]:
    """hopper's move (copy, rename) does what the board shows: a rule with no
    globs yet ("" matches nothing: written for you to fill in) places nothing,
    and a splitter's rules put every file into a branch a hopper watches, never
    loose in its output, where no hopper would take it. A processor's own naming
    can't be read from here, so only move is looked at."""
    problems = []
    folders = stack.folders()
    for hopper in stack.hoppers:
        words = hopper.words
        if not words or words[0] not in blueprint.MOVE_WORDS:
            continue
        rules = blueprint.move_rules(words[1:])
        for rule in rules:
            if rule.destination and rule.globs and not any(rule.globs):
                problems.append(Problem(f"{hopper.label}'s rule into {rule.destination} has no "
                                        "globs yet, so it moves nothing: type them in its form",
                                        [hopper.label]))
        output = folders.get(hopper.output_folder) if hopper.output_folder else None
        if output is None or not output.fans_out:
            continue
        watched = set()
        for folder in folders.values():
            if folder.watched_by and folder.path.parent == output.path:
                watched.add(folder.path.name)
        if not rules:
            problems.append(Problem(f"{hopper.label} moves every file into {output.path.name} as it "
                                    "arrived, outside its branches, where no hopper takes it: give "
                                    "it a rule into each branch", [hopper.label]))
            continue
        reached = set()
        for rule in rules:
            where = rule.destination.split("/", 1)[0] if rule.destination else None
            if where is not None and blueprint.is_template(where):
                branches = chosen_branches(where)
                if branches is None:
                    reached = None              # the branch comes from another field: can't tell
                    continue
                for branch in branches:
                    if branch not in watched:
                        problems.append(Problem(f"{hopper.label}'s {where} chooses {branch}, which no "
                                                f"hopper takes from ({', '.join(sorted(watched))}): add one, "
                                                "or choose from fewer", [hopper.label]))
                if reached is not None:
                    reached |= set(branches)
                continue
            if reached is not None and where is not None:
                reached.add(where)
            if where not in watched:
                placed = rule.destination or "where they arrived"
                problems.append(Problem(f"{hopper.label} moves {' '.join(rule.globs) or 'every file left'} "
                                        f"to {placed}, outside its branches ({', '.join(sorted(watched))}), "
                                        "where no hopper takes them", [hopper.label]))
        for branch in sorted(watched):
            if reached is None:
                break                           # a field we can't read decides: say nothing
            if branch not in reached:
                problems.append(Problem(f"{hopper.label} has no move rule into its branch {branch}, "
                                        "so nothing reaches it", [hopper.label]))
    return problems


CHOOSE = re.compile(r"\{choose:(\d+)\}")


def chosen_branches(where: str) -> list[str] | None:
    """The branches a destination's first folder can be when its only field is
    move's {choose:N} (enc{choose:3}: enc0, enc1, enc2), or None when another
    field decides it, which can't be told from here."""
    found = CHOOSE.findall(where)
    if len(found) != 1 or blueprint.is_template(CHOOSE.sub("", where)):
        return None
    return [CHOOSE.sub(str(number), where) for number in range(int(found[0]))]


CHECKS = (stack_name, hopper_names, inputs, one_watcher, nested_watchers, circles, own_path, one_share,
          broken_pipes, namespaces, move_rules)
