"""The things on the board: a Stack of Hoppers, and the Folders and Shares
they work in. Plain data: no files, no YAML. translate.py reads them from a
compose file and writes them back.

A Hopper keeps its settings as they're written in compose (None when a
setting isn't set). What it actually uses, with hopper's defaults filled in
and relative folders placed beside the input, comes from blueprint.

A Stack's folders aren't stored: Stack.folders() works them out from the
hoppers every time it's asked, so the folders on the board can never drift
from the hoppers' settings.

Each share has two hidden folders that matter here. .hopper holds each hopper's
workspace (.hopper/<name>). .hopperstack holds the chain folders between
hoppers, by stack: one for each hopper fed, named after it
(.hopperstack/<stack>/<hopper>). A stack of single hoppers never needs it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from hopper.spec import contract, folders
from hopper.spec.contract import ContractError
from hopper.spec.old_graph import Graph, Node

from . import blueprint

STACK_FOLDER = folders.STACK_FOLDER     # in each share: the chain folders between hoppers, by stack
OLD_FOLDER = ".hopperyard"              # where they were before hopper-yard 0.10 (pass/, into/, aside/)


@dataclass
class Mount:
    """One of a service's volumes: a path on the NAS (source) seen inside the container (target).

    A trailing slash is dropped from both, so /volume2/movies/ is the same
    place as /volume2/movies: compose itself keeps it on the source and drops
    it from the target, and a share is a mount whose two sides are the same."""
    source: str
    target: str

    def __post_init__(self) -> None:
        self.source = without_trailing_slash(self.source)
        self.target = without_trailing_slash(self.target)


def without_trailing_slash(path: str) -> str:
    """/volume2/movies/ -> /volume2/movies; / stays /."""
    return path.rstrip("/") or ("/" if path.startswith("/") else path)


# A path that is one compose variable, perhaps with a default: ${MOVIES:-/volume2/movies}.
WHOLE_VARIABLE = re.compile(r"\$\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?::?[-?](?P<default>[^}]*))?\}")


@dataclass(frozen=True)
class Share:
    """A shared folder on the NAS (/volume2/movies): a band on the board, and the
    most a hopper's folders may span, since files move by rename."""
    path: PurePosixPath

    @property
    def name(self) -> str:
        """Its last part (movies), read through a compose variable written as the
        whole path: ${MOVIES:-/volume2/movies} is movies, ${MOVIES} is MOVIES."""
        found = WHOLE_VARIABLE.fullmatch(str(self.path))
        if found is None:
            return self.path.name
        default = (found["default"] or "").rstrip("/")
        return PurePosixPath(default).name if default else found["name"]

    def holds(self, folder: PurePosixPath) -> bool:
        return folder == self.path or folder.is_relative_to(self.path)


@dataclass
class Hopper:
    """One hopper: its settings as written in compose, and the service it lives in."""
    name: str | None = None             # HOPPER_NAME
    input: str | None = None            # HOPPER_INPUT
    output: str | None = None           # HOPPER_OUTPUT
    unprocessed: str | None = None      # HOPPER_UNPROCESSED
    workspace: str | None = None        # HOPPER_WORKSPACE (not drawn)
    process: str | None = None          # HOPPER_PROCESS: the processor, by its source, and arguments
    postprocess: str | None = None      # HOPPER_POSTPROCESS: the steps, each by its source
    service: str | None = None          # its compose service
    mounts: list[Mount] = field(default_factory=list)

    @property
    def label(self) -> str:
        """What to call it on the board: its name, or its service while it has none."""
        return self.name or f"({self.service or '?'})"

    # -- its settings, by the names compose uses ---------------------------------------

    def settings(self) -> dict[str, str | None]:
        """Its settings, keyed by their HOPPER_ names (None: not set)."""
        return {blueprint.NAME: self.name, blueprint.INPUT: self.input,
                blueprint.OUTPUT: self.output, blueprint.UNPROCESSED: self.unprocessed,
                blueprint.WORKSPACE: self.workspace, blueprint.PROCESS: self.process,
                blueprint.POSTPROCESS: self.postprocess}

    def uses(self) -> dict[str, str]:
        """The settings it actually runs with: hopper's defaults filled in."""
        return blueprint.fill_in_defaults(self.settings())

    # -- its three folders, as paths -----------------------------------------------------

    @property
    def input_folder(self) -> PurePosixPath | None:
        return PurePosixPath(self.input) if self.input else None

    @property
    def output_folder(self) -> PurePosixPath | None:
        return self._folder(blueprint.OUTPUT)

    @property
    def unprocessed_folder(self) -> PurePosixPath | None:
        return self._folder(blueprint.UNPROCESSED)

    def _folder(self, setting: str) -> PurePosixPath | None:
        if not self.input:
            return None                 # a relative folder is placed beside the input
        return PurePosixPath(self.uses()[setting])

    # -- what it runs --------------------------------------------------------------------

    @property
    def command(self) -> contract.Command | None:
        """Its processor and arguments as hopper reads them (None: hopper wouldn't)."""
        try:
            return blueprint.read_process(self.uses()[blueprint.PROCESS])
        except ContractError:
            return None

    @property
    def words(self) -> list[str]:
        """HOPPER_PROCESS as written, in words: its source, then its arguments ([] if
        hopper couldn't read it)."""
        return self.command.words if self.command else []

    @property
    def arguments(self) -> list[str]:
        return self.words[1:]

    @property
    def processor(self) -> str:
        """What runs, in words: hopper's own, a repository (and its pin), or a folder."""
        command = self.command
        if command is None:
            return f"unknown ({(self.process or '').split()[0] if self.process else '?'!r})"
        source = command.source
        if source.kind == contract.STANDARD:
            return f"hopper's own {command.words[0]}"
        if source.kind == contract.GIT:
            return str(source) + ("" if source.ref else " (unpinned)")
        return source.where

    @property
    def runs(self) -> str:
        """What kind of thing it runs: "repo" (a processor from a repository), "folder"
        (a processor's folder), "built-in" (hopper's own move, copy ... or none),
        "unchosen" (nothing chosen: hopper runs move) or "unknown" (a first word hopper
        refuses)."""
        if not self.process or not self.process.strip():
            return "unchosen"
        command = self.command
        if command is None:
            return "unknown"
        return {contract.STANDARD: "built-in", contract.GIT: "repo",
                contract.PATH: "folder"}[command.source.kind]

    @property
    def decides_itself(self) -> str:
        """Why its output can't be the stack's own folder, when it doesn't run hopper's
        move: nothing says from outside where its processor puts files."""
        command = self.command
        name = command.source.name.removeprefix("hopper-") if command else (self.process or "?").split()[0]
        return f"{self.label} runs {name}, which decides itself where files go"

    @property
    def steps(self) -> list[list[str]] | None:
        """HOPPER_POSTPROCESS as steps, each its words as written; None when there are
        none (unset, or none), [] when hopper couldn't read it."""
        try:
            steps = [step.words for step in blueprint.read_postprocess(self.postprocess)]
        except ContractError:
            return []
        return steps or None

    @property
    def code_folders(self) -> set[str]:
        """The folders and files its code comes from, named by their paths: mounted at
        their own paths like a share, but code, not a share."""
        found = set()
        sources = [self.command.source] if self.command else []
        try:
            sources += [step.source for step in blueprint.read_postprocess(self.postprocess)]
        except ContractError:
            pass
        for source in sources:
            if source.kind == contract.PATH:
                found.add(source.where)
        return found

    # -- where it works ------------------------------------------------------------------

    @property
    def shares(self) -> list[Share]:
        """The shares it mounts: each mounted at its own path on the NAS, which is
        how hopper's shares are mounted (the Docker socket aside)."""
        code = self.code_folders
        return [Share(PurePosixPath(m.source)) for m in self.mounts
                if m.source and m.source == m.target and m.source != blueprint.DOCKER_SOCKET
                and m.source not in code]

    def share_of(self, folder: PurePosixPath | None) -> Share | None:
        """The share it mounts that holds a folder, if any."""
        if folder is None:
            return None
        return next((share for share in self.shares if share.holds(folder)), None)

    @property
    def share(self) -> Share | None:
        """The share it works in: the one holding its input, else the first it mounts."""
        return self.share_of(self.input_folder) or (self.shares[0] if self.shares else None)


@dataclass
class Folder:
    """A folder on the board, and how the hoppers use it.

    Its role follows from its edges: a source is watched and filled by no
    hopper (Syncthing's _download), a sink is filled and watched by none
    (sorted), a folder passed through is both, and a folder that fans out is
    filled by one hopper while hoppers watch folders inside it.
    """
    path: PurePosixPath
    watched_by: list[str] = field(default_factory=list)     # its input (more than one is a problem)
    filled_by: list[str] = field(default_factory=list)      # its output, or an output holding it
    set_aside_by: list[str] = field(default_factory=list)   # its unprocessed folder
    named: bool = False                 # solid on the board: a hopper names it, and it isn't a chain folder
    fans_out: bool = False              # hoppers watch folders inside it

    @property
    def is_chain_folder(self) -> bool:
        """A folder between hoppers, which nobody has to name (under .hopperstack)."""
        return STACK_FOLDER in self.path.parts

    @property
    def is_old_chain_folder(self) -> bool:
        """One from before hopper-yard 0.10, in .hopperyard: connecting its hoppers again
        moves it."""
        return OLD_FOLDER in self.path.parts

    @property
    def stack(self) -> str | None:
        """The stack a chain folder is one of (.hopperstack/<stack>/...)."""
        return (folders.chain(str(self.path)) or (None, None))[0]

    @property
    def taker(self) -> str | None:
        """The hopper a chain folder feeds, by its name; None for the stack's own folder,
        a splitter's output, which holds them all."""
        return (folders.chain(str(self.path)) or (None, None))[1]

    @property
    def role(self) -> str:
        filled = bool(self.filled_by or self.set_aside_by)
        watched = bool(self.watched_by)
        if filled and watched:
            return "passed through"
        if watched:
            return "source"
        if filled and self.fans_out:
            return "fans out"
        if filled:
            return "sink"
        return "orphan"


@dataclass
class Stack:
    """One stack: one compose file holding a group of hoppers and its web UI."""
    name: str | None = None             # compose's top-level name:, the stack's name
    file: str | None = None             # its compose file
    hoppers: list[Hopper] = field(default_factory=list)
    web_ui: str | None = None           # the service running its web UI (hopper-stack)
    other_services: list[str] = field(default_factory=list)   # kept as they are, not modelled
    source: str = ""                    # the file's text when read: saving changes only what differs

    def hopper(self, name: str) -> Hopper:
        for hopper in self.hoppers:
            if hopper.name == name:
                return hopper
        raise KeyError(f"no hopper called {name!r} in the stack")

    def has_hopper(self, name: str) -> bool:
        return any(hopper.name == name for hopper in self.hoppers)

    def shares(self) -> list[Share]:
        """Every share its hoppers mount, in the order they're first met."""
        found: list[Share] = []
        for hopper in self.hoppers:
            found += [share for share in hopper.shares if share not in found]
        return found

    def graph(self) -> Graph:
        """How its hoppers join, as hopper reads it (hopper.spec.graph): by the folders they
        use and, for a splitter, move's rules. By their labels, since a name can be missing."""
        return Graph(Node(hopper.label, str(hopper.input_folder), str(hopper.output_folder),
                          str(hopper.unprocessed_folder), hopper.command)
                     for hopper in self.hoppers if hopper.input_folder is not None)

    def folders(self) -> dict[PurePosixPath, Folder]:
        """Every folder its hoppers use, by path, worked out from their settings."""
        found = {}
        for folder in self.graph().folders.values():
            path = PurePosixPath(folder.path)
            found[path] = Folder(path, folder.watched_by, folder.filled_by, folder.set_aside_by,
                                 fans_out=bool(folder.holds))
        for hopper in self.hoppers:
            for path, written in ((hopper.input_folder, hopper.input), (hopper.output_folder, hopper.output),
                                  (hopper.unprocessed_folder, hopper.unprocessed)):
                if path is not None and written is not None and not found[path].is_chain_folder:
                    found[path].named = True
        return found
