"""Stage 5: the facts as a stack, the one a .stack file holds (hopper.spec.design).

The facts say everything about each hopper, so each of its fields is worked out by itself, and
in no order: a file whose lines are shuffled is the same stack.

    #a | #b         a folder nobody named, that a fills and b watches: .hopperstack/<stack>/b, in
                    the share a works in. b deletes what it takes there, and sets aside where a does
    #a *.x | #b     a's output is .hopperstack/<stack>, and one of move's rules puts *.x in b/
    #a 2| #b        what a sets aside goes to b's folder
    #a *.x > $f     one of move's rules, into the part of a's output that $f is
    $x > #a > $y    in two shares: a works in $y's, where it renames files from its workspace into place

Only what the .hop says is in it: what's left to hopper is left out, a hopper nobody gave an input
has none, and a folder no hopper uses is among the unattached. Nothing here knows of compose, but
for how names.py spells a variable (${BOOKS:-/volume2/books}): here it's ${BOOKS}, its default beside.

Before it goes any further, hopper's own reader has a look at each hopper: what it wouldn't take is
an error, at the hopper's line.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

from hopper.spec import contract, design, folders, settings
from hopper.spec.contract import ContractError
from hopper.spec.design import Design

from .. import blueprint
from ..variables import as_typed, by_name
from .facts import Facts, Plan, Rule
from .mistakes import Mistake, error, error_at
from .names import Folder, Names


@dataclass
class Designed:
    design: Design
    roots: dict[str, list[str]]     # for each hopper, the top folders its folders are in, its own first
    mistakes: list[Mistake]


def design_of(names: Names, facts: Facts) -> Designed:
    return Designer(names, facts).run()


class Designer:
    """A `plan` is what the .hop says of a hopper, and an `item` what the .stack will."""

    def __init__(self, names: Names, facts: Facts):
        self.names = names
        self.plans = facts.plans
        self.variables = {variable.name: variable.default and as_typed(variable.default)
                          for variable in names.variables.values()}     # None: the env file's to give
        self.mistakes: list[Mistake] = []

    def run(self) -> Designed:
        roots = {plan.name: self.roots(plan) for plan in self.plans.values()}
        items = tuple(self.item(plan) for plan in self.plans.values())
        found = Design(self.names.stack, items, self.variables, self.unattached())
        for plan, item in zip(self.plans.values(), items):
            self.check(plan, item)
        return Designed(found, roots, self.mistakes)

    def text(self, spelled: str) -> str:
        """A folder or an address, its variables by their names: the declared ones, and any that's in
        an address as it was typed."""
        for variable in self.names.variables.values():
            spelled = spelled.replace(variable.spelled, f"${{{variable.name}}}")
        return by_name(spelled, self.variables)

    def problem(self, message: str, line: int | None) -> None:
        self.mistakes.append(Mistake("problem", message, line))

    def item(self, plan: Plan) -> dict[str, Any]:
        said = plan.hopper
        # a setting written on the hopper itself is over one from the stack's default ^
        limits = self.settings(plan, {**plan.preprocessor, **said.settings})
        steps = [{**self.code(step[0], step[1:]), **limits["postprocess"]} for step in self.steps(plan)]
        found = {"name": plan.name, "input": self.input(plan), "output": self.output(plan),
                 "unprocessed": self.unprocessed(plan), "workspace": self.workspace(plan), "preprocess": limits["preprocess"],
                 "process": {**self.process(plan), **limits["process"]}, "postprocess": steps,
                 "environment": limits["environment"], "docker": {"env_file": self.names.env} if self.names.env else None}
        return {key: value for key, value in found.items() if value}

    def check(self, plan: Plan, item: dict[str, Any]) -> None:
        try:
            design.write(Design(self.names.stack, (item,), self.variables))
        except ContractError as refused:
            raise error_at(f"#{plan.name}: {str(refused).removeprefix(f'{plan.name}: ')}", plan.hopper) from None

    # -- where it works -------------------------------------------------------------------------

    def upstream(self, plan: Plan) -> Iterator[Plan]:
        """A hopper, the one that feeds it, the one that feeds that ... (each once, round a circle)."""
        seen: set[str] = set()
        while plan.name not in seen:
            yield plan
            seen.add(plan.name)
            if plan.fed_by is None:
                return
            plan = self.plans[plan.fed_by.feeder]

    def taken_from(self, plan: Plan) -> str:
        """The top folder (the share) a hopper takes its files in: its input's; or, of one that's fed, the one
        the hopper that feeds it puts them in; or that of any folder the first of them names."""
        for one in self.upstream(plan):
            if one is not plan and one.output is not None and not one.pipes:
                return one.output.root                      # what one sets aside is beside its output
            first = one
        named = folders_of(first)
        if not named:
            raise error_at(f"#{plan.name} works in no share: none of its folders, nor its feeders', "
                           "is named. Give the first hopper an input ($folder > #hopper)", plan.hopper)
        return (first.input or named[0]).root

    def put_in(self, plan: Plan) -> str:
        """The top folder a hopper puts its files in."""
        return plan.output.root if plan.output is not None and not plan.pipes else self.taken_from(plan)

    def crosses(self, plan: Plan) -> bool:
        """Whether those are two shares, or could be: only two paths typed out in full can say they're one."""
        taken, put = (self.text(root) for root in (self.taken_from(plan), self.put_in(plan)))
        return taken != put and (folders.share(taken) is None or folders.share(taken) != folders.share(put))

    def roots(self, plan: Plan) -> list[str]:
        """The top folders a hopper's folders are in, its input's first."""
        found = [self.taken_from(plan), *(folder.root for folder in folders_of(plan))]
        return [self.text(root) for root in dict.fromkeys(found)]

    def pipe(self, plan: Plan, taker: str | None = None) -> str:
        """The folder between a hopper and one it feeds, or, for no one, the one that holds them all."""
        return folders.chain_folder(self.text(self.put_in(plan)), self.names.stack, taker)

    # -- its folders ------------------------------------------------------------------------------

    def input(self, plan: Plan) -> str | None:
        if plan.fed_by is not None:
            return self.pipe(self.plans[plan.fed_by.feeder], plan.name)
        return self.text(plan.input.path) if plan.input is not None else None

    def output(self, plan: Plan) -> str | None:
        pipes = plan.pipes
        if not pipes:
            return self.text(plan.output.path) if plan.output is not None else None
        if len(pipes) == 1 and not pipes[0].globs:
            return self.pipe(plan, pipes[0].taker)
        processor = plan.hopper.processor
        if processor.source is not None:
            called = contract.Source(contract.GIT, contract.split_address(processor.source)[0]).name.removeprefix("hopper-")
            raise error(f"can't join #{plan.name} to what it feeds: {plan.name} runs {called}, which decides itself where "
                        "files go: give it a folder of its own to split into, and point each hopper at the folder "
                        "inside it that's meant for it", pipes[0].line)
        return self.pipe(plan)

    def unprocessed(self, plan: Plan) -> str | None:
        """Where it's told to. One that's fed and isn't told sets aside where its feeder does, unless a
        hopper takes that. One that crosses shares sets aside beside its output."""
        if plan.aside_pipe is not None:
            return self.pipe(plan, plan.aside_pipe.taker)
        if plan.aside is None and self.crosses(plan):
            return f"{self.text(self.put_in(plan))}/{folders.UNPROCESSED}"
        for one in self.upstream(plan):
            if one.aside_pipe is not None:
                return None
            if one.aside is not None:
                return self.text(one.aside.path)
        if one is plan or one.input is None:
            return None
        there, here = (folders.beside(self.input(at) or "", folders.UNPROCESSED) for at in (one, plan))
        return there if there != here else None         # hopper's own, where the first one is

    def workspace(self, plan: Plan) -> str | None:
        """hopper's own is beside its input, which will do unless it crosses shares."""
        return f"{self.text(self.put_in(plan))}/{folders.default_workspace(plan.name)}" if self.crosses(plan) else None

    def unattached(self) -> tuple[str, ...]:
        """The folders that are declared and that nothing uses: no hopper, nor another folder inside it."""
        declared = [folder for folder in self.names.folders.values() if folder.template is None]
        used = [folder for plan in self.plans.values() for folder in folders_of(plan)]
        return tuple(dict.fromkeys(self.text(folder.path) for folder in declared
                                   if not any(folder.holds(other) for other in used)
                                   and not any(folder.holds(other) and not other.holds(folder) for other in declared)))

    # -- what it runs -----------------------------------------------------------------------------

    def code(self, source: str, arguments: list[str]) -> dict[str, Any]:
        """A processor or a step, by where its code is from."""
        where = self.text(source)
        kind = contract.PATH if where.startswith("/") else contract.GIT if "/" in where else contract.STANDARD
        return {"kind": kind, "name" if kind == contract.STANDARD else "location": where,
                **({"arguments": arguments} if arguments else {})}

    def steps(self, plan: Plan) -> list[list[str]]:
        for step in plan.hopper.steps:
            if step[0] == blueprint.CLASH_STEP:
                self.as_hopper_reads(plan, "+clash", step[1:])
        deletes = any(step[0] == blueprint.DELETE_STEP for step in plan.hopper.steps)
        return plan.hopper.steps + ([] if deletes or plan.fed_by is None else [[blueprint.DELETE_STEP]])

    def settings(self, plan: Plan, said: dict[str, str]) -> dict[str, dict[str, Any]]:
        """Each setting in its place in the JSON. What isn't one of hopper's is for the code it runs."""
        found: dict[str, dict[str, Any]] = {place: {} for place in ("preprocess", "process", "postprocess", "environment")}
        for name, text in said.items():
            setting = settings.BY_VARIABLE.get(name)
            if setting is None or setting.place == settings.CONTAINER:
                found["environment"][name] = text
                continue
            try:
                value = setting.read(text, name)
            except ContractError as refused:
                raise error_at(f"#{plan.name}: {refused}", plan.hopper) from None
            found[setting.place][setting.key] = list(value) if isinstance(value, tuple) else \
                value * setting.seconds if setting.seconds else value
        return found

    def process(self, plan: Plan) -> dict[str, Any]:
        processor, output = plan.hopper.processor, plan.output
        if processor.kind == "move":
            return self.code(processor.kind, self.rules(plan))
        if plan.rules:
            self.problem(f"#{plan.name} runs @{processor.name}, not @move: glob lines are move's rules, "
                         f"so its globs ({' '.join(plan.rules[0].globs)}) do nothing; its processor "
                         "decides what goes where", plan.rules[0].line)
        if output is not None and output.template is not None:
            self.problem(f"${output.name} has fields ({output.template}), which only @move fills: "
                         f"#{plan.name} runs @{processor.name}", plan.said_at.get("output"))
        return self.code(processor.source or processor.kind, processor.arguments)

    # -- move's rules -----------------------------------------------------------------------------

    def rules(self, plan: Plan) -> list[str]:
        """move's arguments: the glob lines' rules, then the ones in its parentheses, then its output's fields."""
        arguments, output = plan.hopper.processor.arguments, plan.output
        rules: list[blueprint.Rule] = []
        for rule in plan.rules:
            destination = self.destination(plan, rule)
            if destination is not None:
                self.as_hopper_reads(plan, "rules", [destination], rule.folder.line if rule.folder else rule.line)
                rules.append(blueprint.Rule(rule.globs, destination))
        self.as_hopper_reads(plan, "rules", arguments)
        rules += blueprint.move_rules(arguments)
        if output is not None and output.template is not None:
            self.as_hopper_reads(plan, "rules", [output.template], output.line)
            rules.append(blueprint.Rule([], output.template))
        words = list(contract.read_process(blueprint.write_move("move", rules)).arguments)
        self.as_hopper_reads(plan, "rules", words)
        return words

    def as_hopper_reads(self, plan: Plan, what: str, words: list[str], line: int | None = None) -> None:
        """Raise an error at the line if hopper would refuse these rules (move's, or clash's)
        and so not start: a field it hasn't, a rule without globs before others. Without a line,
        it's the hopper's."""
        try:
            blueprint.parse_rules(words)
        except blueprint.RuleError as refused:
            message = f"#{plan.name}'s {what}: {refused}"
            if line is None:
                raise error_at(message, plan.hopper) from None
            raise error(message, line) from None

    def destination(self, plan: Plan, rule: Rule) -> str | None:
        """Where a glob line sends its files, inside the hopper's output; None (and a problem) when
        the folder isn't inside it."""
        if rule.taker is not None:
            return f"{rule.taker}/{blueprint.DEFAULT_TEMPLATE}"
        folder, output = rule.folder, plan.output
        if output is not None and output.holds(folder):
            return "/".join([*folder.inside(output), folder.template or blueprint.DEFAULT_TEMPLATE])
        if plan.pipes:
            where = "its output, where its | branches are"
        elif output is None:
            where = "its output (unwritten: hopper's processed, beside its input)"
        else:
            where = f"its output ${output.name}"
        self.problem(f"#{plan.name}'s rule for {' '.join(rule.globs)} goes to ${folder.name}, outside "
                     f"{where}: nothing reaches ${folder.name}, and those files are set aside. "
                     f"Give that branch a hopper (#{plan.name} {' '.join(rule.globs)} | #x > "
                     f"${folder.name}), or name #{plan.name}'s output with ${folder.name} inside it",
                     rule.line)
        return None


def folders_of(plan: Plan) -> list[Folder]:
    """Every folder the .hop names for a hopper."""
    found = [plan.input, plan.output, plan.aside] + [rule.folder for rule in plan.rules]
    return [folder for folder in found if folder is not None]
