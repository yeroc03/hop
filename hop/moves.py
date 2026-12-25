"""moves: what's done to a stack on a board: a hopper added, a line drawn from one to another.

    moves = Moves(stack)                    a Design: it isn't changed
    moves.connect("filter", "movies")       "movies deletes what it takes": what that did besides, in words
    moves.stack                             the stack as it is now

What joins what is asked of the stack's graph, afresh each time. What's changed is a hopper's fields.
A move that can't be made raises MoveError, which says why and what to do instead, and changes nothing.

Nothing follows silently. A hopper given another output leaves the one after it watching a pipe that nothing
fills: rules.py says so, and connecting the two again is what mends it.

The folder between two hoppers is named after the one it feeds (hopper.spec.folders):

    .hopperstack/media/movies     movies' input, whoever fills it: one hopper (a series), several (a fan-in),
                                  or what another sets aside
    .hopperstack/media            a splitter's output: its rules put files in the ones inside it
"""
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import PurePosixPath
from typing import Any, Iterable, Mapping

from hopper.spec import contract, folders, graph, settings
from hopper.spec.design import Design, fill, known_values
from hopper.spec.graph import OUTPUT, UNPROCESSED

from . import blueprint
from .compose import project_name_problem
from .mounts import mounts, places, share_of

Item = dict[str, Any]
CHANGEABLE = ("input", "output", "unprocessed", "workspace", "process", "postprocess", "preprocess", "environment")
PORTS = ("input", OUTPUT, UNPROCESSED)
DELETE = {"kind": contract.STANDARD, "name": blueprint.DELETE_STEP}
NOTHING_YET = ""                                # a glob that matches nothing, until the real ones are typed


class MoveError(Exception):
    """That can't be done. The message says why, and what to do instead."""


class Moves:
    def __init__(self, stack: Design):
        self.was = stack
        self.items: dict[str, Item] = {item["name"]: copy.deepcopy(item) for item in stack.hoppers}
        self.loose = list(stack.unattached_folders)
        self.known = known_values(stack, {})

    @property
    def stack(self) -> Design:
        """The stack as it is now. A folder that a hopper uses isn't loose any more."""
        joined = self.graph()
        loose = tuple(folder for folder in self.loose if not (self.real(folder) in joined and joined.degree(self.real(folder))))
        return replace(self.was, hoppers=tuple(self.items.values()), unattached_folders=loose)

    def graph(self) -> graph.Graph:
        return graph.to_graph(replace(self.was, hoppers=tuple(self.items.values()), unattached_folders=()))

    # -- the stack, its hoppers and its loose folders -------------------------------------------------

    def name_stack(self, name: str) -> None:
        """Only while it has none, or no hoppers: their data and the folders between them are under its name."""
        problem = project_name_problem(name)
        if problem:
            raise MoveError(problem)
        if self.was.name and self.was.name != name and self.items:
            raise MoveError(f"the stack is already called {self.was.name}, and its hoppers keep their data under "
                            "that name: renaming it would leave their job history behind")
        self.was = replace(self.was, name=name)

    def add(self, name: str, share: str, **fields: Any) -> None:
        """A new hopper, in a share. Its input can be left for a line to give it. Until it has a folder there, it
        mounts the share for its own sake: nothing else says where it is."""
        problem = contract.name_problem(name)
        if problem:
            raise MoveError(problem)
        if name in self.items:
            raise MoveError(f"the stack already has a hopper called {name}")
        if not self.was.name:
            raise MoveError("name the stack first: its hoppers keep their data under its name")
        watched = fields.get("input")
        if watched and not self.is_in(watched, share):
            raise MoveError(f"{watched} isn't in the share {share}")
        self.items[name] = {"name": name, **{key: value for key, value in fields.items() if value}}
        if not any(self.is_in(path, share) for path in self.places(name).values()):
            self.items[name]["docker"] = {**self.items[name].get("docker", {}), "volumes": [f"{share}:{share}"]}

    def remove(self, name: str) -> None:
        """One that it fed is left watching a pipe nothing fills."""
        del self.items[self.item(name)["name"]]

    def change(self, name: str, fields: Mapping[str, Any]) -> None:
        """Some of a hopper's fields, as its form has them (None: it's left to hopper). Not its name: its data and its
        history are kept under that."""
        item = self.item(name)
        for key, value in fields.items():
            if key not in CHANGEABLE:
                raise MoveError(f"{name}'s {key} can't be changed here")
            item.pop(key, None)
            if value:
                item[key] = value

    def add_folder(self, folder: str) -> None:
        """A folder that nothing uses yet."""
        path = PurePosixPath(folder)
        if not folders.is_absolute(folder) or ".." in path.parts:
            raise MoveError(f"{folder} isn't a full path (/volume2/movies/extras, say)")
        if self.share_with(folder) is None:
            raise MoveError(f"{folder} isn't inside one of the stack's shares ({', '.join(self.shares()) or 'none yet: add a hopper first'})")
        self.not_hidden(folder, "they make the folders there themselves")
        if self.real(folder) in graph.to_graph(self.stack):
            raise MoveError(f"{path} is on the board already")
        self.loose.append(str(path))

    def drop_folder(self, folder: str) -> None:
        found = next((one for one in self.stack.unattached_folders if self.real(one) == self.real(folder)), None)
        if found is None:
            raise MoveError(f"{folder} is joined to a hopper: change that hopper's settings to take it off the board"
                            if self.real(folder) in self.graph() else f"there's no folder {folder} on the board")
        self.loose.remove(found)

    # -- lines ----------------------------------------------------------------------------------------

    def point(self, name: str, port: str, folder: str) -> bool:
        """A line between a hopper and a folder: it watches it, fills it, or sets aside into it. False when it did already."""
        if port not in PORTS:
            raise MoveError(f"a hopper has no port called {port!r}")
        item, now = self.item(name), self.places(name).get(port)
        if now is not None and self.real(now) == self.real(folder):
            return False
        item[port] = folder
        return True

    def connect(self, feeder: str, taker: str) -> str | None:
        """What one places is the other's to take. Into the pipe that feeds the taker, beside whatever fills it already;
        or, when it watches a folder somebody named, into that one."""
        giving, taking, share = self.pair(feeder, taker)
        fed = self.fed_by(feeder)
        if taker not in fed:
            if fed:
                raise MoveError(f"{feeder} already feeds {fed[0]}: to feed both, give each a branch (fan-out), or put a "
                                "splitter in between")
            pipe = self.pipe(share, taker)
            if self.is_fed_by_a_pipe(taker) or not taking.get("input"):
                if self.same(self.places(feeder).get(UNPROCESSED), pipe):
                    raise MoveError(f"what {feeder} sets aside goes to {taker} already: a hopper's output and what it sets "
                                    "aside can't share a folder")
                self.watch_pipe(taker, pipe)
                giving[OUTPUT] = pipe
            else:
                giving[OUTPUT] = taking["input"]
        self.keep_out_of_the_pipes(taker, feeder)
        return self.deletes(taker)

    def connect_aside(self, feeder: str, taker: str) -> str | None:
        """What one couldn't place is the other's to try (.hop's 2|)."""
        giving, _, share = self.pair(feeder, taker)
        output = giving.get(OUTPUT)
        if output and folders.is_absolute(output) and not folders.chain(output):
            share = self.share(output)                          # it sets aside beside its output
        pipe = self.pipe(share, taker)
        if self.same(self.places(feeder).get(OUTPUT), pipe):
            raise MoveError(f"what {feeder} places goes to {taker} already: a hopper's output and what it sets aside can't "
                            "share a folder")
        self.watch_pipe(taker, pipe)
        giving[UNPROCESSED] = pipe
        self.keep_out_of_the_pipes(taker, feeder)
        return self.deletes(taker)

    def fan_out(self, feeder: str, taker: str) -> str | None:
        """One feeds another as well as every hopper it feeds now. Its output is then the stack's own folder, that
        holds every pipe, and move's rules say whose each file is: one is added for each, its globs left to type.
        Only for a hopper that runs hopper's own move: what another processor does with its output can't be known."""
        giving, _, share = self.pair(feeder, taker)
        command = graph.runs(self.graph(), feeder)
        if command.source.kind != contract.STANDARD:
            raise MoveError(f"{feeder} runs {command.name.removeprefix('hopper-')}, which decides itself where files go: give it a "
                            "folder of its own to split into, and point each hopper at the folder inside it that's meant for it")
        takers = [name for name in self.fed_by(feeder) if name != taker] + [taker]
        for name in takers:
            self.can_leave_its_folder(name, taker, feeder)
        giving[OUTPUT] = folders.chain_folder(share, self.was.name)
        said = []
        for name in takers:
            self.watch_pipe(name, self.pipe(share, name))
            self.keep_out_of_the_pipes(name, feeder)
            said.append(self.deletes(name))
        said.append(self.branch_rules(feeder, takers))
        return "; ".join(filter(None, said)) or None

    def insert(self, new: str, before: str) -> str | None:
        """Put a hopper in front of another. It takes over what that one watched, and feeds it."""
        newcomer, taking, share = self.pair(new, before)
        if newcomer.get("input"):
            raise MoveError(f"{new} already watches {newcomer['input']}")
        its_own = self.places(before)
        if UNPROCESSED in its_own and UNPROCESSED not in newcomer:
            newcomer[UNPROCESSED] = its_own[UNPROCESSED]
        if self.is_fed_by_a_pipe(before):
            self.hand_over(before, new, self.pipe(share, new))
            self.keep_out_of_the_pipes(new, before)
            self.deletes(new)
        elif taking.get("input"):
            newcomer["input"] = taking["input"]
        taking.pop("input", None)
        said = self.connect(new, before)
        self.stay_where_they_were(before, its_own)
        return said

    def join_folders(self, source: str, sink: str, name: str) -> None:
        """A line from one folder to another: a new hopper that moves files between them, its globs left to type."""
        if self.same(source, sink):
            raise MoveError("a folder can't feed itself")
        share = self.share_with(source)
        if share is None or self.share_with(sink) is None:
            raise MoveError(f"{source if share is None else sink} isn't inside one of the stack's shares")
        for folder in (source, sink):
            self.not_hidden(folder, "draw from a hopper instead")
        found = self.graph()
        watching = graph.watching(found, self.real(source)) if self.real(source) in found else []
        if watching:
            raise MoveError(f"{watching[0]} already watches {source}: only one hopper may watch a folder (a splitter can fan it out)")
        self.add(name, share, input=source, output=sink,
                 process={"kind": contract.STANDARD, "name": contract.MOVE, "arguments": [NOTHING_YET, blueprint.DEFAULT_TEMPLATE]})

    # -- pipes ----------------------------------------------------------------------------------------

    def pair(self, feeder: str, taker: str) -> tuple[Item, Item, str]:
        """The two to join, and the share the pipe between them goes in: the one the feeder works in."""
        giving, taking = self.item(feeder), self.item(taker)
        if not self.was.name:
            raise MoveError("name the stack first: the folders between its hoppers are under its name")
        if feeder == taker:
            raise MoveError(f"{feeder} can't feed itself")
        share = self.works_in(feeder) or self.works_in(taker)
        if share is None:
            raise MoveError(f"{feeder} works in no share yet: give it a folder first")
        return giving, taking, share

    def pipe(self, share: str, taker: str) -> str:
        return folders.chain_folder(share, self.was.name, taker)

    def is_fed_by_a_pipe(self, name: str) -> bool:
        return folders.chain(self.items[name].get("input")) is not None

    def watch_pipe(self, name: str, pipe: str) -> None:
        """A hopper watches its pipe. One that watched another, in another share say: whatever filled that comes along."""
        item, before = self.items[name], self.items[name].get("input")
        if self.same(before, pipe):
            return
        its_own = self.places(name)
        if folders.chain(before):
            self.fill_instead(before, pipe)
        item["input"] = pipe
        self.stay_where_they_were(name, its_own)

    def fill_instead(self, before: str, pipe: str) -> None:
        for name, item in self.items.items():
            for exit in (OUTPUT, UNPROCESSED):
                if self.same(self.places(name).get(exit), before):
                    item[exit] = pipe

    def stay_where_they_were(self, name: str, before: Mapping[str, str]) -> None:
        """A hopper that watches another folder now: what was said beside the old one (sorted) is written out, if
        that would be somewhere else."""
        for key in (OUTPUT, UNPROCESSED, "workspace"):
            if key in self.items[name] and key in before and not self.same(self.places(name).get(key), before[key]):
                self.items[name][key] = before[key]

    def keep_out_of_the_pipes(self, taker: str, feeder: str) -> None:
        """A hopper fed by a pipe has no folder of its own in there. It sets aside where its feeder does; and one that
        puts its files in another share works in that one, since they're moved there by being renamed."""
        item = self.items[taker]
        if not self.is_fed_by_a_pipe(taker):
            return
        for key in ("workspace", UNPROCESSED):
            if folders.chain(item.get(key)) and not self.feeds_by(taker, key):
                del item[key]
        output, here = item.get(OUTPUT), self.share(item["input"])
        there = self.share(output) if output and folders.is_absolute(output) else here
        if not self.same(there, here):
            for key, usual in (("workspace", folders.default_workspace(taker)), (UNPROCESSED, folders.UNPROCESSED)):
                if not self.is_in(item.get(key) or here, there):
                    item[key] = f"{there}/{usual}"
        aside = self.places(feeder).get(UNPROCESSED)
        if UNPROCESSED not in item and aside and not folders.chain(aside) and not self.same(aside, self.places(taker)[UNPROCESSED]):
            item[UNPROCESSED] = aside

    def deletes(self, taker: str) -> str | None:
        """A hopper fed by a pipe deletes what it takes there (the owner's choice): nobody else would, and it can be
        made again as long as the first hopper keeps its own input. To keep the copies, take the step off. Says so
        when it's done now."""
        steps = self.items[taker].get("postprocess", [])
        read = all(step["kind"] != contract.PATH or folders.is_absolute(step["location"]) for step in steps)
        if not self.is_fed_by_a_pipe(taker) or not read or any(step.get("name") == blueprint.DELETE_STEP for step in steps):
            return None
        limits = {setting.key: steps[0][setting.key] for setting in settings.of(settings.POSTPROCESS) if steps and setting.key in steps[0]}
        self.items[taker]["postprocess"] = [*steps, {**DELETE, **limits}]
        return f"{taker} deletes what it takes"

    # -- a splitter's rules -----------------------------------------------------------------------------

    def branch_rules(self, feeder: str, takers: list[str]) -> str | None:
        """A rule into the pipe of each hopper that none goes to yet. The ones it had stay, and a last one that
        takes every file left stays last."""
        rules = self.rules(feeder)
        covered = blueprint.named_branches(words(rules)) if rules else []
        missing = [name for name in takers if name not in covered]
        if not missing:
            return None
        last = [rule for rule in rules[-1:] if not rule.globs or rule.destination is None]
        new = [blueprint.Rule([NOTHING_YET], f"{name}/{{name}}") for name in missing]
        self.set_rules(feeder, rules[:len(rules) - len(last)] + new + last)
        return f"give {feeder} move rules into {', '.join(missing)}"

    def rules(self, name: str) -> list[blueprint.Rule]:
        """move's rules in a hopper. all is one that takes everything, and none has none."""
        said = self.items[name].get("process", {})
        if said.get("name") == contract.ALL:
            return [blueprint.Rule(["*"], None)]
        return blueprint.move_rules(said.get("arguments", [])) if "location" not in said else []

    def set_rules(self, name: str, rules: list[blueprint.Rule]) -> None:
        said = {"kind": contract.STANDARD, "name": contract.MOVE, **self.items[name].get("process", {})}
        word = contract.MOVE if said["name"] in contract.WHOLE else said["name"]
        self.items[name]["process"] = {**said, "name": word, "arguments": words(rules)}

    def can_leave_its_folder(self, name: str, new: str, feeder: str) -> None:
        """A hopper that watches a folder somebody named can go to a pipe instead, unless others fill it too."""
        watched = self.items[name].get("input")
        if not watched or folders.chain(watched):
            return
        found, output = self.graph(), self.places(feeder).get(OUTPUT)
        if name != new and not self.same(watched, output):
            raise MoveError(f"{feeder} splits into folders you named: point {new} at one inside {output}")
        others = [one for one in graph.filling(found, self.real(watched)) + graph.setting_aside(found, self.real(watched)) if one != feeder]
        if others:
            raise MoveError(f"{others[0]} fills {watched} too, which {name} would stop watching: put a splitter between "
                            f"{feeder} and the hoppers it feeds")

    def hand_over(self, taker: str, newcomer: str, pipe: str) -> None:
        """Everything that fills one hopper's pipe fills another's instead: a splitter's rules into it too."""
        found, before = self.graph(), self.items[taker]["input"]
        for feeder in graph.filling(found, self.real(before)):
            if graph.exit_of(found, feeder, OUTPUT) == self.real(before):
                continue
            rules = self.rules(feeder)
            if taker not in {(rule.destination or "").split("/", 1)[0] for rule in rules}:
                raise MoveError(f"{feeder} spreads files over {taker} and others by a field in its rule: give {taker} a rule of "
                                "its own first")
            for rule in rules:
                first, slash, rest = (rule.destination or "").partition("/")
                if first == taker:
                    rule.destination = f"{newcomer}{slash}{rest}"
            self.set_rules(feeder, rules)
        self.fill_instead(before, pipe)
        self.items[newcomer]["input"] = pipe

    # -- asking -----------------------------------------------------------------------------------------

    def item(self, name: str) -> Item:
        if name not in self.items:
            raise MoveError(f"there's no hopper called {name} in the stack")
        return self.items[name]

    def places(self, name: str) -> dict[str, str]:
        """A hopper's folders, whole, in the .stack's words."""
        return places(self.items[name], self.known)

    def fed_by(self, name: str) -> list[str]:
        """The hoppers one feeds with what it places."""
        found = self.graph()
        lines = found.out_edges(graph.hopper_id(name), data=True)
        return list(dict.fromkeys(taker for _, folder, line in lines if line["exit"] == OUTPUT for taker in graph.watching(found, folder)))

    def feeds_by(self, name: str, exit: str) -> bool:
        """Whether what goes there is another hopper's to take."""
        folder, found = self.places(name).get(exit), self.graph()
        return bool(folder) and self.real(folder) in found and bool(graph.watching(found, self.real(folder)))

    def real(self, folder: str) -> str:
        return str(PurePosixPath(fill(folder, self.known)))

    def same(self, one: str | None, other: str | None) -> bool:
        return one is not None and other is not None and self.real(one) == self.real(other)

    def is_in(self, folder: str, share: str) -> bool:
        return PurePosixPath(self.real(folder)).is_relative_to(self.real(share))

    def share(self, folder: str) -> str:
        """The share a folder is in; of a pipe, the folder .hopperstack is in."""
        return folders.base(folder) if folders.chain(folder) else share_of(folder, self.known)

    def works_in(self, name: str) -> str | None:
        """The share a hopper is in: its input's; or, of one without, that of any folder it has, or one it mounts."""
        item = self.items[name]
        given = [item[key] for key in PORTS if item.get(key) and folders.is_absolute(item[key])]
        return self.share(given[0]) if given else next(iter(mounted(item)), None)

    def shares(self) -> list[str]:
        """Every share the stack's hoppers are in."""
        found = [share for item in self.items.values() for share in (*mounts(item, self.known), *mounted(item))]
        return list({self.real(share): share for share in reversed(found)}.values())[::-1]

    def share_with(self, folder: str) -> str | None:
        return next((share for share in self.shares() if self.is_in(folder, share) and not self.same(folder, share)), None)

    def not_hidden(self, folder: str, instead: str) -> None:
        if any(part in (folders.WORKSPACE_FOLDER, folders.STACK_FOLDER) for part in PurePosixPath(folder).parts):
            raise MoveError(f"{folder} is in a hidden folder that hopper keeps for itself: {instead}")


def mounted(item: Mapping[str, Any]) -> Iterable[str]:
    """What a hopper mounts at its own path for no folder's sake."""
    for volume in item.get("docker", {}).get("volumes", []):
        source, _, target = str(volume).partition(":")
        if source.startswith(("/", "$")) and source == target and source != blueprint.DOCKER_SOCKET:
            yield source


def words(rules: list[blueprint.Rule]) -> list[str]:
    """Rules as move's arguments."""
    return [word for rule in rules for word in (*rule.globs, *([rule.destination] if rule.destination else []))]
