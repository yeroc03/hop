"""The board's actions on a Stack: what naming a stack, adding a hopper and
drawing an edge between two hoppers will do.

Each action changes hoppers' settings and nothing else. The folders follow,
since a Stack works them out from its hoppers. A single setting needs no
action: set it on the hopper (hopper.output = "sorted").

Nothing cascades silently. Changing a hopper's output breaks the pipe to the
hopper after it (checks.broken_pipes reports it), and connecting the two again
is what changes that hopper's input.

The chain folders between hoppers are hopper-yard's, in the share's
.hopperyard folder, in a namespace of the stack's own:

    .hopperyard/media/pass/filter           filter's output, one hopper's input (series)
    .hopperyard/media/pass/split/ebooks     one branch of split's output (fan-out)
    .hopperyard/media/into/movies           movies' input, filled by several (fan-in)

Series and fan-out folders are named after the hopper that fills them, fan-in
after the one that watches them. A hopper fed from a chain folder keeps its
own things out of the yard: its workspace goes in the share's .hopper (hopper's
own folder), and what it sets aside in a real unprocessed folder.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from . import blueprint, templates
from .compose import project_name_problem
from .model import ASIDE, YARD_FOLDER, Hopper, Mount, Share, Stack
from .templates import DEFAULT_SETUP, Setup
from .translate import read_stack


class EditError(Exception):
    """The board can't do that. The message says why, and what to do instead."""


# -- the stack ---------------------------------------------------------------------------

def new_stack(name: str, file: str, setup: Setup = DEFAULT_SETUP) -> Stack:
    """A new, empty stack: its name, its compose file, and the group's web UI."""
    problem = project_name_problem(name)
    if problem:
        raise EditError(problem)
    return read_stack(templates.new_stack_text(name, setup), file)


def name_stack(stack: Stack, name: str) -> None:
    """Give the stack its name. Only while it has none or no hoppers: each
    hopper's data folder and the stack's chain folders are under its name."""
    problem = project_name_problem(name)
    if problem:
        raise EditError(problem)
    if stack.name is not None and stack.name != name and stack.hoppers:
        raise EditError(f"the stack is already called {stack.name}, and its hoppers keep their "
                        "data under that name: renaming it would leave their job history behind")
    stack.name = name


# -- hoppers -----------------------------------------------------------------------------

def add_hopper(stack: Stack, name: str, share: str, input: str | None = None,
               output: str | None = None, unprocessed: str | None = None,
               process: str | None = None, process_repo: str | None = None,
               postprocess: str | None = None, setup: Setup = DEFAULT_SETUP) -> Hopper:
    """Add a hopper to the stack, in a share (its band on the board).

    Its input may be left out, to be set by connecting it to another hopper.
    Its mounts are the Docker socket, its data folder, and the share.
    """
    problem = blueprint.name_problem(name)
    if problem:
        raise EditError(problem)
    if stack.has_hopper(name) or name in stack.other_services or name == stack.web_ui:
        raise EditError(f"the stack already has a service called {name}")
    if stack.name is None:
        raise EditError("name the stack first: its hoppers keep their data under its name")
    band = Share(PurePosixPath(share))
    if input is not None and not (input.startswith("$") or band.holds(PurePosixPath(input))):
        raise EditError(f"{input} isn't in the share {share}")

    hopper = Hopper(name=name, input=input, output=output, unprocessed=unprocessed,
                    process=process, process_repo=process_repo, postprocess=postprocess,
                    service=name)
    hopper.mounts = [Mount(blueprint.DOCKER_SOCKET, blueprint.DOCKER_SOCKET),
                     Mount(templates.data_folder(setup, stack.name, name), blueprint.DATA_DIR),
                     Mount(share, share)]
    stack.hoppers.append(hopper)
    return hopper


def remove_hopper(stack: Stack, name: str) -> None:
    """Take a hopper out. A hopper it fed is left watching a broken pipe."""
    stack.hoppers.remove(stack.hopper(name))


# The settings a hopper's form can change. Not its name: its service, its data
# folder and its job history are named after it.
CHANGEABLE = ("input", "output", "unprocessed", "workspace", "process", "process_repo", "postprocess")


def change_hopper(stack: Stack, name: str, changes: dict[str, str | None]) -> None:
    """Change a hopper's own settings, as its form does. A blank value unsets
    a setting: hopper's default. Nothing else changes: a new output breaks the
    pipe to the hopper after it, and checks.broken_pipes says so."""
    hopper = stack.hopper(name)
    for key in changes:
        if key not in CHANGEABLE:
            raise EditError(f"{name}'s {key} can't be changed here")
    for key, value in changes.items():
        setattr(hopper, key, (value or "").strip() or None)


# -- connecting hoppers ------------------------------------------------------------------

def connect(stack: Stack, upstream: str, downstream: str, branch: str | None = None) -> str | None:
    """Make one hopper feed another: an edge drawn from upstream to downstream.

    - With a branch: fan-out. Downstream watches one branch of upstream's
      output (pass/<upstream>/<branch>); upstream's module decides what goes
      in each branch.
    - Downstream already fed from a chain folder by another hopper: fan-in.
      Every hopper feeding it, upstream too, now fills into/<downstream>.
    - Downstream with no input, or a chain folder nothing else fills: in
      series. Upstream's output becomes downstream's input (pass/<upstream>).
    - Downstream watching a real folder (_download): upstream places its files
      there too, beside whatever else fills it (fan-in into that folder).

    A hopper fed from a chain folder deletes what it takes there (deletes);
    returns that in words when it's given the step, else None.
    """
    if stack.name is None:
        raise EditError("name the stack first: its chain folders are under its name")
    feeder, taker = stack.hopper(upstream), stack.hopper(downstream)
    if feeder is taker:
        raise EditError(f"{upstream} can't feed itself")
    share = feeder.share
    if share is None:
        raise EditError(f"{upstream} mounts no share")
    if share not in taker.shares:
        raise EditError(f"{downstream} doesn't mount {share.path}, the share {upstream} works in: "
                        "a pipeline stays in one share, since files move by rename")

    if branch is not None:
        _fan_out(stack, feeder, taker, share, branch)
    else:
        _refuse_if_watched(stack, feeder, taker)
        current = stack.folders().get(taker.input_folder) if taker.input_folder else None
        others = [name for name in current.filled_by if name != feeder.name] if current else []
        if current is not None and current.is_chain_folder and others:
            _fan_in(stack, feeder, taker, share, current.path)
        elif current is None or current.is_chain_folder:
            _in_series(stack, feeder, taker, share)
        else:
            feeder.output = taker.input
    _keep_out_of_the_yard(taker, feeder, share)
    return deletes(taker)


def connect_aside(stack: Stack, upstream: str, downstream: str) -> str | None:
    """Make what one hopper sets aside feed another (.hop's 2|): upstream's
    unprocessed folder becomes a chain folder named after the hopper it feeds,
    aside/<downstream>, which downstream watches. The one case of setting aside
    into the yard (checks.namespaces allows it): downstream must set aside
    somewhere of its own, since the pipe is its feeder's unprocessed folder.

    Like any hopper fed from a chain folder, downstream deletes what it takes
    and keeps its workspace out of the yard. Returns that in words, or None."""
    if stack.name is None:
        raise EditError("name the stack first: its chain folders are under its name")
    feeder, taker = stack.hopper(upstream), stack.hopper(downstream)
    if feeder is taker:
        raise EditError(f"{upstream} can't feed itself")
    share = feeder.share
    if share is None:
        raise EditError(f"{upstream} mounts no share")
    if share not in taker.shares:
        raise EditError(f"{downstream} doesn't mount {share.path}, the share {upstream} works in: "
                        "a pipeline stays in one share, since files move by rename")
    folder = chain_folder(share, stack.name, ASIDE, taker.name)
    feeder.unprocessed = folder
    taker.input = folder
    _keep_out_of_the_yard(taker, feeder, share)
    return deletes(taker)


def fan_out(stack: Stack, upstream: str, downstream: str) -> str | None:
    """Make upstream feed downstream as well as every hopper it feeds now: each
    gets a branch of its output named after it (pass/<upstream>/<taker>), and
    upstream's module decides what goes in each.

    When upstream has no module of its own (none chosen yet, or hopper's own
    move or none), it's given move rules into its branches, leaving only the
    globs to type (branch_rules). A module is left alone: it may name files
    its own way. Returns what was written, in words, or None."""
    feeder = stack.hopper(upstream)
    output = feeder.output_folder
    whole = stack.folders().get(output) if output else None
    said = []
    for taker in list(whole.watched_by) if whole else []:
        if taker != downstream:
            said.append(connect(stack, upstream, taker, branch=taker))
    said.append(connect(stack, upstream, downstream, branch=downstream))
    said.append(branch_rules(stack, feeder))
    return "; ".join(note for note in said if note) or None


def deletes(taker: Hopper) -> str | None:
    """A hopper fed from a chain folder deletes the originals it takes there
    (decided by the owner, 2026-12-04). What's in a chain folder is an
    intermediate product: wanted rarely, and made again by running the
    pipeline again, as long as the first hopper keeps its own input. Without
    delete a chain folder keeps a copy of everything that passed through, since
    hopper's move never deletes its input. To keep them, take the step off.
    Returns what was done, in words, or None (not fed from the yard, or it
    deletes already)."""
    if taker.input_folder is None or YARD_FOLDER not in taker.input_folder.parts:
        return None
    steps = taker.steps
    if steps == []:
        return None                         # hopper couldn't read them: left as written
    if steps and any(step[:1] == [blueprint.DELETE_STEP] for step in steps):
        return None
    mounted = any(mount.target == blueprint.POSTPROCESS_DIR for mount in taker.mounts)
    taker.postprocess = blueprint.with_step(taker.postprocess, blueprint.DELETE_STEP, mounted)
    return f"{taker.name} deletes what it takes from {taker.input_folder.parent.name}/{taker.input_folder.name}"


def branches(stack: Stack, feeder: Hopper) -> list[str]:
    """The branches of a hopper's output that hoppers watch (pass/<feeder>/<branch>),
    in the order of the hoppers watching them."""
    output = feeder.output_folder
    if output is None:
        return []
    found = []
    for hopper in stack.hoppers:
        folder = hopper.input_folder
        if folder is not None and folder.parent == output and folder.name not in found:
            found.append(folder.name)
    return found


def branch_rules(stack: Stack, feeder: Hopper) -> str | None:
    """Give a splitter move rules into its branches, one a line, each with a
    glob that matches nothing ("") until you type the real ones:

        move
        "" ebooks/{name}
        "" comics/{name}

    Only for a splitter with no module of its own: none chosen yet, or hopper's
    none (which places nothing, so can't fill a branch), get these rules;
    hopper's move, copy or rename keeps its rules and gains one for each branch
    no rule goes to yet. A module (from git or mounted) is left as it is: you
    may have a plan for it (it may name files itself). Returns what was
    written, in words, or None."""
    names = branches(stack, feeder)
    if not names:
        return None
    kind, words = feeder.runs, feeder.words
    first = words[0] if words else ""
    if kind == "unchosen" or (kind == "built-in" and first in blueprint.NONE_WORDS):
        word, rules = "move", []
    elif kind == "built-in" and first in blueprint.MOVE_WORDS:
        word, rules = first, blueprint.move_rules(words[1:])
    else:
        return None
    covered = {rule.destination.split("/", 1)[0] for rule in rules if rule.destination}
    missing = [blueprint.Rule([""], f"{name}/{{name}}") for name in names if name not in covered]
    if not missing:
        return None
    # A rule with no globs takes every file left, so it stays last; so do globs
    # with no destination after them.
    last = [rule for rule in rules[-1:] if not rule.globs or rule.destination is None]
    keep = rules[:len(rules) - len(last)]
    feeder.process = blueprint.write_move(word, keep + missing + last)
    branch_names = ", ".join(rule.destination.split("/", 1)[0] for rule in missing)
    return f"give {feeder.name} move rules into {branch_names}"


def join_folders(stack: Stack, source: str, sink: str, name: str,
                 setup: Setup = DEFAULT_SETUP) -> Hopper:
    """A line drawn from one folder to another: a new hopper that moves files
    from the first into the second, with a move rule whose globs are yours to
    type ("" matches nothing until then):

        move
        "" {parent}/{name}

    Both folders must be in one of the stack's shares, the same one (files move
    by rename), outside the hidden folders; the first may not be watched by a
    hopper already."""
    first, second = PurePosixPath(source), PurePosixPath(sink)
    if first == second:
        raise EditError("a folder can't feed itself")
    share = next((s for s in stack.shares() if s.holds(first) and s.path != first), None)
    if share is None:
        raise EditError(f"{source} isn't inside one of the stack's shares")
    if not (share.holds(second) and share.path != second):
        raise EditError(f"{sink} isn't in {share.path}, the share {source} is in: "
                        "files move by rename, which can't cross shares")
    for path in (first, second):
        if YARD_FOLDER in path.parts or blueprint.WORKSPACE_FOLDER in path.parts:
            raise EditError(f"{path} is a folder hopper or hopper-yard keeps for itself: "
                            "draw from a hopper instead")
    watched = stack.folders().get(first)
    if watched is not None and watched.watched_by:
        raise EditError(f"{watched.watched_by[0]} already watches {source}: only one hopper may "
                        "watch a folder (a splitter can fan it out)")
    process = blueprint.write_move("move", [blueprint.Rule([""], blueprint.DEFAULT_TEMPLATE)])
    return add_hopper(stack, name, str(share.path), input=source, output=sink,
                      process=process, setup=setup)


def insert_before(stack: Stack, new: str, existing: str) -> str | None:
    """Put a hopper in front of another: the new one takes over the existing
    one's input, and feeds it (filter in front of movies, say)."""
    newcomer, taker = stack.hopper(new), stack.hopper(existing)
    if newcomer.input is not None:
        raise EditError(f"{new} already watches {newcomer.input}")
    set_aside_before = taker.unprocessed_folder
    newcomer.input, taker.input = taker.input, None
    if newcomer.unprocessed is None and set_aside_before is not None:
        newcomer.unprocessed = str(set_aside_before)
    return connect(stack, new, existing)


def _in_series(stack: Stack, feeder: Hopper, taker: Hopper, share: Share) -> None:
    folder = chain_folder(share, stack.name, "pass", feeder.name)
    feeder.output = folder
    taker.input = folder


def _fan_out(stack: Stack, feeder: Hopper, taker: Hopper, share: Share, branch: str) -> None:
    if not branch or "/" in branch or branch.startswith("."):
        raise EditError(f"a branch is one folder's name, not {branch!r}")
    base = chain_folder(share, stack.name, "pass", feeder.name)
    for folder in stack.folders().values():
        if folder.path == PurePosixPath(base) and any(name != taker.name for name in folder.watched_by):
            raise EditError(f"{folder.watched_by[0]} watches all of {feeder.name}'s output: "
                            f"connect it to a branch first, then add more branches")
    if feeder.output_folder != PurePosixPath(base):
        _refuse_if_watched(stack, feeder, taker)
        feeder.output = base
    taker.input = f"{base}/{branch}"


def _fan_in(stack: Stack, feeder: Hopper, taker: Hopper, share: Share, shared: PurePosixPath) -> None:
    for name in stack.folders()[shared].filled_by:
        if name != feeder.name and stack.hopper(name).output_folder != shared:
            raise EditError(f"{taker.name} watches a branch of {name}'s output: "
                            "a branch can't take a second feeder (fan-in into a branch)")
    into = chain_folder(share, stack.name, "into", taker.name)
    for hopper in stack.hoppers:
        if hopper.output_folder == shared:
            hopper.output = into
    feeder.output = into
    taker.input = into


def _refuse_if_watched(stack: Stack, feeder: Hopper, taker: Hopper) -> None:
    """Refuse to move a hopper's output away from hoppers it already feeds."""
    output = feeder.output_folder
    if output is None:
        return
    for folder in stack.folders().values():
        inside = folder.path == output or folder.path.is_relative_to(output)
        watchers = [name for name in folder.watched_by if name != taker.name]
        if inside and watchers:
            raise EditError(f"{feeder.name} already feeds {watchers[0]}: to feed both, give each "
                            "a branch (fan-out), or put a splitter in between")


def _keep_out_of_the_yard(taker: Hopper, feeder: Hopper, share: Share) -> None:
    """A hopper fed from a chain folder would put its workspace and what it sets
    aside beside that folder, inside .hopperyard (hopper's defaults are beside
    the input). Give it its workspace in the share's .hopper, as every other
    hopper has, and an unprocessed folder outside: its feeder's, or the share's."""
    if taker.input_folder is None or YARD_FOLDER not in taker.input_folder.parts:
        return
    if not _outside_the_yard(taker.workspace):
        taker.workspace = str(share.path / blueprint.WORKSPACE_FOLDER / taker.name)
    if not _outside_the_yard(taker.unprocessed):
        outside = feeder.unprocessed_folder
        if outside is None or YARD_FOLDER in outside.parts:
            outside = share.path / "_unprocessed"
        taker.unprocessed = str(outside)


def _outside_the_yard(folder: str | None) -> bool:
    """A folder written as an absolute path, and not inside .hopperyard."""
    return (folder is not None and blueprint.is_absolute(folder)
            and YARD_FOLDER not in PurePosixPath(folder).parts)


def chain_folder(share: Share, stack: str, kind: str, name: str) -> str:
    """A folder between hoppers: <share>/.hopperyard/<stack>/pass/<feeder>,
    <share>/.hopperyard/<stack>/into/<watcher>, or
    <share>/.hopperyard/<stack>/aside/<watcher> (one hopper's leftovers)."""
    return str(share.path / YARD_FOLDER / stack / kind / name)
