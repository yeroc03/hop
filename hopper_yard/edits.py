"""The board's actions on a Stack: what naming a stack, adding a hopper and
drawing an edge between two hoppers will do.

Each action changes hoppers' settings and nothing else. The folders follow,
since a Stack works them out from its hoppers. A single setting needs no
action: set it on the hopper (hopper.output = "sorted").

Nothing cascades silently. Changing a hopper's output breaks the pipe to the
hopper after it (checks.broken_pipes reports it), and connecting the two again
is what changes that hopper's input.

The chain folders between hoppers are in the share's .hopperstack, one for each
hopper fed, named after it (hopper.spec.folders):

    .hopperstack/media/movies     movies' input, whoever fills it: one hopper (a
                                  series), several (a fan-in), what another sets aside
    .hopperstack/media            a splitter's output: move's rules put files in the
                                  folders of the hoppers it feeds (movies/{name})

A hopper fed from one keeps its own things out of there: its workspace goes in
the share's .hopper (hopper's own folder), and what it sets aside in a real
unprocessed folder.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from hopper.spec import contract, folders
from hopper.spec.graph import OUTPUT

from . import blueprint, templates
from .compose import project_name_problem
from .model import OLD_FOLDER, STACK_FOLDER, Hopper, Mount, Share, Stack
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
               process: str | None = None,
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
                    process=process, postprocess=postprocess,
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
CHANGEABLE = ("input", "output", "unprocessed", "workspace", "process", "postprocess")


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

def connect(stack: Stack, upstream: str, downstream: str) -> str | None:
    """Make one hopper feed another: an edge drawn from upstream to downstream.

    - Downstream with no input, or fed from a chain folder: upstream fills its
      chain folder, beside whatever fills it already (a series, or a fan-in).
    - Downstream watching a real folder (_download): upstream places its files
      there too, beside whatever else fills it (fan-in into that folder).

    A hopper fed from a chain folder deletes what it takes there (deletes);
    returns that in words when it's given the step, else None.
    """
    feeder, taker, share = _pair(stack, upstream, downstream)
    feeds = [edge.taker for edge in stack.graph().fed_by(feeder.label) if edge.kind == OUTPUT]
    if taker.label not in feeds or _is_old(taker.input_folder):
        others = [name for name in feeds if name != taker.label]
        if others:
            raise EditError(f"{upstream} already feeds {others[0]}: to feed both, give each a branch "
                            "(fan-out), or put a splitter in between")
        if taker.input_folder is None or _is_pipe(taker.input_folder):
            pipe = _pipe(share, stack, taker)
            if str(feeder.unprocessed_folder) == pipe:
                raise EditError(f"what {upstream} sets aside goes to {downstream} already: a hopper's output "
                                "and what it sets aside can't share a folder")
            _give_pipe(stack, taker, pipe)
            feeder.output = pipe
        else:
            feeder.output = taker.input
    _keep_out_of_the_pipes(taker, feeder, share)
    return deletes(taker)


def connect_aside(stack: Stack, upstream: str, downstream: str) -> str | None:
    """Make what one hopper sets aside feed another (.hop's 2|): upstream's
    unprocessed folder becomes downstream's chain folder. Downstream must set
    aside somewhere of its own, since the pipe is its feeder's unprocessed folder.

    Like any hopper fed from a chain folder, downstream deletes what it takes
    and keeps its workspace out of there. Returns that in words, or None."""
    feeder, taker, share = _pair(stack, upstream, downstream)
    pipe = _pipe(share, stack, taker)
    if str(feeder.output_folder) == pipe:
        raise EditError(f"what {upstream} places goes to {downstream} already: a hopper's output and what it "
                        "sets aside can't share a folder")
    _give_pipe(stack, taker, pipe)
    feeder.unprocessed = pipe
    _keep_out_of_the_pipes(taker, feeder, share)
    return deletes(taker)


def fan_out(stack: Stack, upstream: str, downstream: str) -> str | None:
    """Make upstream feed downstream as well as every hopper it feeds now. Its
    output becomes the stack's own folder, which holds every chain folder, and
    move's rules say whose each file goes to: a rule for each hopper it feeds,
    leaving only the globs to type:

        move
        "" ebooks/{name}
        "" comics/{name}

    The glob "" matches nothing until you type the real ones. Rules it has
    already stay. Only for a hopper that runs hopper's own move (or nothing yet,
    or none): another processor decides itself where files go, so it writes into
    folders you name. Returns what was done, in words, or None."""
    feeder, taker, share = _pair(stack, upstream, downstream)
    if feeder.runs not in ("built-in", "unchosen"):
        raise EditError(f"{decides_itself(feeder)}: give it a folder of its own to split into, and point "
                        "each hopper at the folder inside it that's meant for it")
    edges = [edge for edge in stack.graph().fed_by(feeder.label) if edge.kind == OUTPUT]
    takers = [stack.hopper(edge.taker) for edge in edges if edge.taker != taker.label] + [taker]
    used = stack.folders()
    for one in takers:
        folder = used.get(one.input_folder)
        if folder is None or _is_pipe(folder.path):
            continue
        others = [name for name in folder.filled_by + folder.set_aside_by if name != feeder.label]
        if one is not taker and folder.path != feeder.output_folder:
            raise EditError(f"{upstream} splits into folders you named: point {downstream} at one inside "
                            f"{feeder.output_folder}")
        if others:
            raise EditError(f"{others[0]} fills {folder.path} too, which {one.label} would stop watching: "
                            f"put a splitter between {upstream} and the hoppers it feeds")
    feeder.output = folders.chain_folder(str(share.path), stack.name)
    said = []
    for one in takers:
        _give_pipe(stack, one, _pipe(share, stack, one))
        _keep_out_of_the_pipes(one, feeder, share)
        said.append(deletes(one))
    said.append(_branch_rules(feeder, [one.name for one in takers]))
    return "; ".join(note for note in said if note) or None


def decides_itself(hopper: Hopper) -> str:
    """Why a hopper's output can't be the stack's own folder."""
    name = hopper.command.source.name.removeprefix("hopper-") if hopper.command else (hopper.process or "?").split()[0]
    return f"{hopper.label} runs {name}, which decides itself where files go"


def deletes(taker: Hopper) -> str | None:
    """A hopper fed from a chain folder deletes the originals it takes there
    (decided by the owner, 2026-12-04). What's in a chain folder is an
    intermediate product: wanted rarely, and made again by running the
    pipeline again, as long as the first hopper keeps its own input. Without
    delete a chain folder keeps a copy of everything that passed through, since
    hopper's move never deletes its input. To keep them, take the step off.
    Returns what was done, in words, or None (not fed from a chain folder, or it
    deletes already)."""
    if taker.input_folder is None or not _is_pipe(taker.input_folder):
        return None
    steps = taker.steps
    if steps == []:
        return None                         # hopper couldn't read them: left as written
    if steps and any(step[:1] == [blueprint.DELETE_STEP] for step in steps):
        return None
    taker.postprocess = blueprint.with_step(taker.postprocess, blueprint.DELETE_STEP)
    return f"{taker.name} deletes what it takes"


def _branch_rules(feeder: Hopper, names: list[str]) -> str | None:
    """Give a splitter a move rule into each of these hoppers' folders that none goes to
    yet. The words it had stay: move, copy or rename, and its rules."""
    command = feeder.command
    if feeder.runs == "unchosen" or command.written == contract.NONE:
        word, rules = "move", []            # none places nothing, so it can't fill a branch
    else:
        word = "move" if command.written == contract.ALL else command.words[0]
        rules = blueprint.move_rules(command.arguments)
    covered = blueprint.named_branches(command.arguments) if rules else []
    missing = [name for name in names if name not in covered]
    if not missing:
        return None
    # A rule with no globs takes every file left, so it stays last; so do globs
    # with no destination after them.
    last = [rule for rule in rules[-1:] if not rule.globs or rule.destination is None]
    keep = rules[:len(rules) - len(last)]
    new = [blueprint.Rule([""], f"{name}/{{name}}") for name in missing]
    feeder.process = blueprint.write_move(word, keep + new + last)
    return f"give {feeder.name} move rules into {', '.join(missing)}"


def insert_before(stack: Stack, new: str, existing: str) -> str | None:
    """Put a hopper in front of another: the new one takes over the existing
    one's input, and feeds it (filter in front of movies, say). A chain folder
    has the name of the hopper it feeds, so what filled the existing one's fills
    the new one's instead."""
    newcomer, taker, share = _pair(stack, new, existing)
    if newcomer.input is not None:
        raise EditError(f"{new} already watches {newcomer.input}")
    set_aside_before = taker.unprocessed_folder
    if newcomer.unprocessed is None and set_aside_before is not None:
        newcomer.unprocessed = str(set_aside_before)
    if taker.input_folder is not None and _is_pipe(taker.input_folder):
        _hand_over(stack, taker, newcomer, _pipe(share, stack, newcomer))
        _keep_out_of_the_pipes(newcomer, taker, share)
        deletes(newcomer)
    else:
        newcomer.input = taker.input
    taker.input = None
    return connect(stack, new, existing)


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
        if _is_pipe(path) or blueprint.WORKSPACE_FOLDER in path.parts:
            raise EditError(f"{path} is a folder hopper or hopper-yard keeps for itself: "
                            "draw from a hopper instead")
    watched = stack.folders().get(first)
    if watched is not None and watched.watched_by:
        raise EditError(f"{watched.watched_by[0]} already watches {source}: only one hopper may "
                        "watch a folder (a splitter can fan it out)")
    process = blueprint.write_move("move", [blueprint.Rule([""], blueprint.DEFAULT_TEMPLATE)])
    return add_hopper(stack, name, str(share.path), input=source, output=sink,
                      process=process, setup=setup)


# -- chain folders ---------------------------------------------------------------------------

def _pair(stack: Stack, upstream: str, downstream: str) -> tuple[Hopper, Hopper, Share]:
    """The two hoppers to join, and the share they do it in."""
    if stack.name is None:
        raise EditError("name the stack first: its chain folders are under its name")
    feeder, taker = stack.hopper(upstream), stack.hopper(downstream)
    if feeder is taker:
        raise EditError(f"{upstream} can't feed itself")
    share = feeder.share or taker.share
    if share is None:
        raise EditError(f"{upstream} mounts no share")
    if share not in taker.shares or share not in feeder.shares:
        raise EditError(f"{downstream} doesn't mount {share.path}, the share {upstream} works in: "
                        "a pipeline stays in one share, since files move by rename")
    return feeder, taker, share


def _pipe(share: Share, stack: Stack, taker: Hopper) -> str:
    """The chain folder that feeds a hopper."""
    return folders.chain_folder(str(share.path), stack.name, taker.name)


def _is_pipe(folder: PurePosixPath) -> bool:
    """Whether a folder is one between hoppers: in .hopperstack, or in .hopperyard, where
    they were before."""
    return STACK_FOLDER in folder.parts or _is_old(folder)


def _is_old(folder: PurePosixPath | None) -> bool:
    return folder is not None and OLD_FOLDER in folder.parts


def _give_pipe(stack: Stack, taker: Hopper, pipe: str) -> None:
    """Have a hopper watch its chain folder. If it watched another one, from before
    .hopperstack, whatever filled that comes along."""
    before = taker.input_folder
    if before is not None and str(before) != pipe and _is_pipe(before):
        for hopper in stack.hoppers:
            if hopper.output_folder == before:
                hopper.output = pipe
            if hopper.unprocessed_folder == before:
                hopper.unprocessed = pipe
    if str(before) != pipe:
        taker.input = pipe


def _hand_over(stack: Stack, taker: Hopper, newcomer: Hopper, pipe: str) -> None:
    """Everything that fills one hopper's chain folder fills another's instead: a
    splitter's rules into it too."""
    before = taker.input_folder
    for edge in stack.graph().feeding(taker.label):
        feeder = stack.hopper(edge.feeder)
        if not edge.within:
            continue
        rules = blueprint.move_rules(feeder.command.arguments) if feeder.runs == "built-in" else []
        if taker.name not in {(rule.destination or "").split("/", 1)[0] for rule in rules}:
            raise EditError(f"{feeder.name} spreads files over {taker.name} and others by a field in its rule: "
                            f"give {taker.name} a rule of its own first")
        for rule in rules:
            first, slash, rest = (rule.destination or "").partition("/")
            if first == taker.name:
                rule.destination = f"{newcomer.name}{slash}{rest}"
        feeder.process = blueprint.write_move(feeder.command.words[0], rules)
    for hopper in stack.hoppers:
        if hopper.output_folder == before:
            hopper.output = pipe
        if hopper.unprocessed_folder == before:
            hopper.unprocessed = pipe
    newcomer.input = pipe


def _keep_out_of_the_pipes(taker: Hopper, feeder: Hopper, share: Share) -> None:
    """A hopper fed from a chain folder is given its workspace, in the share's
    .hopper as every other hopper's is, and an unprocessed folder: its feeder's,
    or the share's. hopper 0.12 puts them there by itself; an older one would put
    them beside the chain folder, among the stack's."""
    if taker.input_folder is None or not _is_pipe(taker.input_folder):
        return
    if not _outside_the_pipes(taker.workspace):
        taker.workspace = str(share.path / blueprint.WORKSPACE_FOLDER / taker.name)
    if not _outside_the_pipes(taker.unprocessed):
        outside = feeder.unprocessed_folder
        if outside is None or _is_pipe(outside):
            outside = share.path / folders.UNPROCESSED
        taker.unprocessed = str(outside)


def _outside_the_pipes(folder: str | None) -> bool:
    """A folder written as an absolute path, and not a chain folder."""
    return (folder is not None and blueprint.is_absolute(folder)
            and not _is_pipe(PurePosixPath(folder)))
