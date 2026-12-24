"""Stage 5: the facts replayed as board actions, into a Stack.

Board actions are gestures (connect looks at the stack to decide whether a
pipe is in series, a fan-out or a fan-in), while facts have no order. So the
facts are replayed in fixed phases, never in the order of their lines, and a
file whose lines are shuffled builds the same stack:

    1  new_stack, then add_hopper for each hopper, in the order they're
       declared: its share from its input's lineage, its processor and steps
    2  the folders the graph names: input, output, unprocessed, set directly
    3  pipes, by feeder: one plain | connects in series, globs or several
       takers fan out; 2| is connect_aside
    4  move's rules, from the glob lines and | branches, replacing the
       placeholders fan_out wrote (branch_rules)
    5  the settings a hopper's preprocessor gives (^base(--quiet 10m)) and
       its own (FILEBOT_IDS=...), which Hopper has no field for: kept apart
       here, set on the service once its text is written

Each action runs on behalf of one fact, so an EditError becomes an error at
that fact's line. What the board's actions derive (chain folders, delete on a
hopper fed from one, a workspace outside the yard) is theirs, never made here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from hopper.spec import contract

from .. import blueprint, edits
from ..edits import EditError
from ..model import Mount, Stack
from ..templates import DEFAULT_SETUP, Setup
from . import preprocessor
from .facts import Facts, Plan
from .mistakes import HopError, Mistake
from .names import Folder, Processor, Names


def at_its_own_path(path: str, mount: Mount) -> bool:
    """Whether a mount already shows path at its own path: a share holding a step's file."""
    return mount.source == mount.target and PurePosixPath(path).is_relative_to(mount.source)


@dataclass
class Built:
    stack: Stack
    settings: dict[str, dict[str, str]]         # each hopper's other settings, phase 5
    mistakes: list[Mistake] = field(default_factory=list)


def for_compose(text: str) -> str:
    """A value with every $ doubled, so compose passes it on as written: the
    last thing done to an argument, after it's quoted for hopper."""
    return text.replace("$", "$$")


def as_typed(text: str) -> str:
    """for_compose, undone: a value from a compose file as the .hop has it."""
    return text.replace("$$", "$")


def command(words: list[str]) -> str:
    """Words as one of hopper's command lines, quoted only where its split needs it."""
    return " ".join(blueprint.quote(word) for word in words)


def steps_setting(steps: list[list[str]]) -> str | None:
    """HOPPER_POSTPROCESS for these steps: one a line, as the owner writes them;
    unset when there are none. A source is written as it is (it may hold ${PROCESSORS});
    only the arguments' $ are doubled."""
    if not steps:
        return None
    return ";\n".join(" ".join([blueprint.quote(words[0]), for_compose(command(words[1:]))]).rstrip()
                       for words in steps)


def build(names: Names, facts: Facts, file: str, setup: Setup = DEFAULT_SETUP) -> Built:
    return Builder(names, facts, file, setup).run()


class Builder:
    def __init__(self, names: Names, facts: Facts, file: str, setup: Setup):
        self.names = names
        self.facts = facts
        self.file = file
        self.setup = setup
        self.mistakes: list[Mistake] = []

    def fail(self, message: str, line: int | None, column: int | None = None) -> HopError:
        return HopError([Mistake("error", message, line, column)])

    def problem(self, message: str, line: int | None) -> None:
        self.mistakes.append(Mistake("problem", message, line))

    def run(self) -> Built:
        try:
            self.stack = edits.new_stack(self.names.stack, self.file, self.setup)
        except EditError as error:
            raise self.fail(str(error), 1) from None
        plans = list(self.facts.plans.values())
        for plan in plans:
            self.add(plan)
        for plan in plans:
            self.folders(plan)
        for plan in plans:
            self.pipes(plan)
        for plan in plans:
            self.rules(plan)
        # a setting written on the hopper itself is over one from the stack's default ^
        settings = {plan.name: preprocessor.in_order({**plan.preprocessor, **plan.hopper.settings})
                    for plan in plans}
        return Built(self.stack, settings, self.mistakes)

    # -- phase 1: the hoppers ------------------------------------------------------------------

    def add(self, plan: Plan) -> None:
        hopper = plan.hopper
        share = self.share(plan, set())
        if share is None:
            raise self.fail(f"#{hopper.name} works in no share: none of its folders, nor its feeders', "
                            "is named. Give the first hopper an input ($folder > #hopper)",
                            hopper.line, hopper.column)
        try:
            made = edits.add_hopper(self.stack, hopper.name, share, process=self.process(hopper.processor),
                                    postprocess=steps_setting(hopper.steps), setup=self.setup)
        except EditError as error:
            raise self.fail(str(error), hopper.line, hopper.column) from None
        for folder in self.folders_of(plan):
            if not any(mount.source == folder.root and mount.target == folder.root for mount in made.mounts):
                made.mounts.append(Mount(folder.root, folder.root))     # checks.one_share says so
        for source in self.folder_sources(hopper):          # code you're working on, at its own path
            if not any(at_its_own_path(source, mount) for mount in made.mounts):
                made.mounts.append(Mount(source, source))

    def share(self, plan: Plan, seen: set[str]) -> str | None:
        """The share a hopper works in: its input's root, else its feeder's, else
        the root of any folder it names."""
        if plan.input is not None:
            return plan.input.root
        if plan.fed_by is not None and plan.fed_by.feeder not in seen:
            seen.add(plan.name)
            return self.share(self.facts.plans[plan.fed_by.feeder], seen)
        folders = self.folders_of(plan)
        return folders[0].root if folders else None

    def folders_of(self, plan: Plan) -> list[Folder]:
        found = [plan.input, plan.output, plan.aside] + [rule.folder for rule in plan.rules]
        return [folder for folder in found if folder is not None]

    def process(self, processor: Processor) -> str:
        """HOPPER_PROCESS for a processor: its source, then its arguments. The source
        is written as it is (it may hold ${PROCESSORS}); only the arguments' $ are doubled."""
        if processor.kind == "move":
            return "move"                       # phase 4 writes its rules
        if processor.kind in contract.WHOLE:
            return processor.kind               # all, none: a command in a word
        arguments = for_compose(command(processor.arguments))
        return " ".join(part for part in (blueprint.quote(processor.source), arguments) if part)

    def folder_sources(self, hopper) -> list[str]:
        """The folders and files its code comes from, named by their paths."""
        found = [hopper.processor.source] if hopper.processor.kind == "folder" else []
        found += [step[0] for step in hopper.steps if step and step[0].startswith("/")]
        return found

    # -- phase 2: the folders the graph names ---------------------------------------------------

    def folders(self, plan: Plan) -> None:
        hopper = self.stack.hopper(plan.name)
        if plan.input is not None:
            hopper.input = plan.input.path
        if plan.output is not None:
            hopper.output = plan.output.path
        if plan.aside is not None:
            hopper.unprocessed = plan.aside.path

    # -- phase 3: pipes -------------------------------------------------------------------------

    def pipes(self, plan: Plan) -> None:
        pipes = plan.pipes
        at = plan.aside_pipe                # the pipe being made, for the error
        try:
            if plan.aside_pipe is not None:
                edits.connect_aside(self.stack, plan.name, plan.aside_pipe.taker)
            at = pipes[0] if pipes else at
            if len(pipes) == 1 and not pipes[0].globs:
                edits.connect(self.stack, plan.name, pipes[0].taker)
            else:
                order = list(self.facts.plans)
                for pipe in sorted(pipes, key=lambda pipe: order.index(pipe.taker)):
                    edits.fan_out(self.stack, plan.name, pipe.taker)
        except EditError as error:
            raise self.fail(f"can't join #{plan.name} to what it feeds: {error}", at.line) from None

    # -- phase 4: move's rules ------------------------------------------------------------------

    def rules(self, plan: Plan) -> None:
        hopper = self.stack.hopper(plan.name)
        processor = plan.hopper.processor
        output = plan.output
        for step in plan.hopper.steps:
            if step and step[0] == blueprint.CLASH_STEP:
                self.as_hopper_reads(plan, "+clash", step[1:])
        if processor.kind != "move":
            if plan.rules:
                self.problem(f"#{plan.name} runs @{processor.name}, not @move: glob lines are move's rules, "
                             f"so its globs ({' '.join(plan.rules[0].globs)}) do nothing; its processor "
                             "decides what goes where", plan.rules[0].line)
            if output is not None and output.template is not None:
                self.problem(f"${output.name} has fields ({output.template}), which only @move fills: "
                             f"#{plan.name} runs @{processor.name}", plan.said_at.get("output"))
            return
        rules: list[blueprint.Rule] = []
        for rule in plan.rules:
            destination = self.destination(plan, rule)
            if destination is not None:
                self.as_hopper_reads(plan, "rules", [destination], rule.folder.line if rule.folder else rule.line)
                rules.append(blueprint.Rule(rule.globs, destination))
        self.as_hopper_reads(plan, "rules", processor.arguments)
        rules += blueprint.move_rules(processor.arguments)
        if output is not None and output.template is not None:
            self.as_hopper_reads(plan, "rules", [output.template], output.line)
            rules.append(blueprint.Rule([], output.template))
        words = blueprint.write_move("move", rules)
        self.as_hopper_reads(plan, "rules", blueprint.read_process(words).arguments)
        hopper.process = for_compose(words)

    def as_hopper_reads(self, plan: Plan, what: str, words: list[str], line: int | None = None) -> None:
        """Raise an error at the line if hopper would refuse these rules (move's, or clash's)
        and so not start: a field it hasn't, a rule without globs before others. Without a line,
        it's the hopper's."""
        try:
            blueprint.parse_rules(words)
        except blueprint.RuleError as error:
            where = (line, None) if line is not None else (plan.hopper.line, plan.hopper.column)
            raise self.fail(f"#{plan.name}'s {what}: {error}", *where) from None

    def destination(self, plan: Plan, rule) -> str | None:
        """Where a glob line sends its files, inside the hopper's output; None
        (and a problem) when the folder isn't inside it."""
        hopper = self.stack.hopper(plan.name)
        if rule.taker is not None:
            # hopper.output, not output_folder: the pipe wrote it in full, and a hopper nothing feeds
            # (a problem, for the checks to say) has no output_folder
            branch = self.stack.hopper(rule.taker).input_folder.relative_to(hopper.output)
            return f"{branch}/{blueprint.DEFAULT_TEMPLATE}"
        folder, output = rule.folder, plan.output
        if output is None or not output.holds(folder):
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
        inside = folder.inside(output)
        return "/".join([*inside, folder.template or blueprint.DEFAULT_TEMPLATE])
