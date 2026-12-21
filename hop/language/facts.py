"""Stage 4: graph lines into facts about each hopper.

Every graph line states facts, and the facts are merged per hopper ("every
graph line is a fact"): the same fact twice is one fact, and order matters
only among one hopper's rules, since the first match wins. What a hopper's
facts can't all be (two inputs, two outputs, two feeders) is an error here,
since the compose file has one HOPPER_INPUT and one HOPPER_OUTPUT to say it
with (hop-compiler.md: "can compose say it?").

    $f > #h             Plan.input
    #h > $f             Plan.output
    #h 2> $f            Plan.aside
    #h *.jpg > $f       a Rule (move's), into a folder
    #a | #b             a Pipe; with globs, also a Rule, into b's branch
    #a 2| #b            a Pipe from a's unprocessed exit (aside)

Then the stack's defaults (default ^p > $x 2> $y) fill in what each hopper left
unwritten, and only that: no default is ever made up here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .mistakes import HopError, Mistake, error_at
from .names import Folder, Hopper, Names
from .parse import Link, Program


@dataclass
class Pipe:
    feeder: str
    taker: str
    globs: list[str]
    line: int
    aside: bool = False         # 2|: from the feeder's unprocessed exit


@dataclass
class Rule:
    """One of move's rules: these globs go into a folder, or into a taker's branch."""
    globs: list[str]
    line: int
    folder: Folder | None = None
    taker: str | None = None


@dataclass
class Plan:
    """Everything the graph says about one hopper."""
    hopper: Hopper
    input: Folder | None = None
    fed_by: Pipe | None = None
    output: Folder | None = None
    aside: Folder | None = None
    rules: list[Rule] = field(default_factory=list)
    pipes: list[Pipe] = field(default_factory=list)          # | to the hoppers it feeds
    aside_pipe: Pipe | None = None                           # 2|
    lines: list[int] = field(default_factory=list)           # the graph lines it's on
    said_at: dict[str, int] = field(default_factory=dict)    # "input", "output", "aside" -> line
    defaulted: list[str] = field(default_factory=list)       # "output", "aside": from default
    preprocessor: dict[str, str] = field(default_factory=dict)  # the settings its ^ gives, or the stack's

    @property
    def name(self) -> str:
        return self.hopper.name


@dataclass
class Facts:
    plans: dict[str, Plan]          # by hopper, in the order they're declared
    notes: list[Mistake] = field(default_factory=list)


def gather(program: Program, names: Names) -> Facts:
    return Gatherer(program, names).run()


class Gatherer:
    def __init__(self, program: Program, names: Names):
        self.program = program
        self.names = names
        self.plans = {name: Plan(hopper) for name, hopper in names.hoppers.items()}
        self.errors: list[Mistake] = []

    def run(self) -> Facts:
        for link in self.program.links:
            try:
                self.link(link)
            except HopError as error:
                self.errors += error.errors
        if not self.errors:
            self.defaults()
            for plan in self.plans.values():
                self.keep(self.used, plan)
        if self.errors:
            raise HopError(self.errors)
        return Facts(self.plans)

    def keep(self, work, *arguments) -> None:
        try:
            work(*arguments)
        except HopError as error:
            self.errors += error.errors

    def link(self, link: Link) -> None:
        plan = self.plans[link.hopper.text]
        if link.line not in plan.lines:
            plan.lines.append(link.line)
        folder = self.names.folders[link.folder.text] if link.folder is not None else None
        globs = [glob.text for glob in link.globs]

        if link.kind == "watch":
            self.one_input(plan, link)
            if folder.template is not None:
                raise error_at(f"{link.folder.raw} has fields ({folder.template}): a hopper watches "
                               "a folder, not a destination", link.folder)
            self.once(plan, "input", folder, link)
        elif link.kind == "fill" and globs:
            plan.rules.append(Rule(globs, link.line, folder=folder))
        elif link.kind == "fill":
            if plan.pipes:
                raise error_at(f"#{plan.name} has one output: it already feeds #{plan.pipes[0].taker} "
                               f"(line {plan.pipes[0].line}), so it can't fill {link.folder.raw} too",
                               link.folder)
            self.once(plan, "output", folder, link)
        elif link.kind == "aside":
            if folder.template is not None:
                raise error_at(f"{link.folder.raw} has fields ({folder.template}): what's set aside "
                               "keeps the layout it arrived in", link.folder)
            if plan.aside_pipe is not None:
                raise error_at(f"#{plan.name}'s leftovers go to #{plan.aside_pipe.taker} through 2| "
                               f"(line {plan.aside_pipe.line}): a hopper with 2| has no 2> of its own",
                               link.folder)
            self.once(plan, "aside", folder, link)
        else:
            self.pipe(plan, link, globs)

    def pipe(self, feeder: Plan, link: Link, globs: list[str]) -> None:
        taker = self.plans[link.taker.text]
        if link.line not in taker.lines:
            taker.lines.append(link.line)
        if taker is feeder:
            raise error_at(f"{link.hopper.raw} can't feed itself", link.taker)
        aside = link.kind == "aside_pipe"
        if taker.fed_by is not None and (taker.fed_by.feeder != feeder.name or taker.fed_by.aside != aside):
            raise error_at(f"#{taker.name} is fed already, by #{taker.fed_by.feeder} (line "
                           f"{taker.fed_by.line}): a merge needs a named folder that both fill "
                           f"(#{taker.fed_by.feeder} > $merge, #{feeder.name} > $merge, $merge > #{taker.name})",
                           link.taker)
        self.one_input(taker, link, piped=True)
        if aside:
            if feeder.aside is not None:
                raise error_at(f"#{feeder.name} sets aside into ${feeder.aside.name} (line "
                               f"{feeder.said_at['aside']}): a hopper with 2| has no 2> of its own", link.hopper)
            if feeder.aside_pipe is not None and feeder.aside_pipe.taker != taker.name:
                raise error_at(f"#{feeder.name}'s leftovers already go to #{feeder.aside_pipe.taker} "
                               f"(line {feeder.aside_pipe.line}): one 2| per hopper", link.taker)
            pipe = feeder.aside_pipe or Pipe(feeder.name, taker.name, [], link.line, aside=True)
            feeder.aside_pipe = pipe
        else:
            if feeder.output is not None:
                raise error_at(f"#{feeder.name} has one output: it already fills ${feeder.output.name} "
                               f"(line {feeder.said_at['output']}), so it can't feed #{taker.name} too",
                               link.taker)
            pipe = next((p for p in feeder.pipes if p.taker == taker.name), None)
            if pipe is None:
                pipe = Pipe(feeder.name, taker.name, globs, link.line)
                feeder.pipes.append(pipe)
            if globs:
                feeder.rules.append(Rule(globs, link.line, taker=taker.name))
        taker.fed_by = pipe

    def one_input(self, plan: Plan, link: Link, piped: bool = False) -> None:
        """A hopper has one input: a folder it watches, or a pipe that feeds it."""
        if piped and plan.input is not None:
            raise error_at(f"#{plan.name} watches ${plan.input.name} (line {plan.said_at['input']}): "
                           f"a hopper has one input, so {link.hopper.raw} can't feed it too", link.taker)
        if not piped and plan.fed_by is not None:
            raise error_at(f"#{plan.name} is fed by #{plan.fed_by.feeder} (line {plan.fed_by.line}): "
                           f"a hopper has one input, so it can't watch {link.folder.raw} too", link.folder)

    def once(self, plan: Plan, what: str, folder: Folder, link: Link) -> None:
        """Set one of a hopper's folders: the same one again is the same fact,
        another is two of what a hopper has one of."""
        now = getattr(plan, what)
        if now is not None and now is not folder:
            word = {"input": "watches", "output": "fills", "aside": "sets aside into"}[what]
            raise error_at(f"#{plan.name} {word} ${now.name} (line {plan.said_at[what]}) and "
                           f"{link.folder.raw}: a hopper has one {what}", link.folder)
        setattr(plan, what, folder)
        plan.said_at.setdefault(what, link.line)

    def defaults(self) -> None:
        fill = self.program.defaults.get("fill")
        aside = self.program.defaults.get("aside")
        for plan in self.plans.values():
            own = plan.hopper.preprocessor
            plan.preprocessor = (self.names.default_preprocessor or {}) if own is None else own
            if fill is not None and plan.output is None and not plan.pipes:
                plan.output = self.names.folders[fill.text]
                plan.said_at["output"] = fill.line
                plan.defaulted.append("output")
            if aside is not None and plan.aside is None and plan.aside_pipe is None:
                plan.aside = self.names.folders[aside.text]
                plan.said_at["aside"] = aside.line
                plan.defaulted.append("aside")

    def used(self, plan: Plan) -> None:
        hopper = plan.hopper
        if not plan.lines:
            raise HopError([Mistake("error", f"#{hopper.name} is never in the graph: give it an input "
                                             f"($folder > #{hopper.name}) or a feeder (#x | #{hopper.name})",
                                    hopper.line, hopper.column)])
        if plan.fed_by is not None and plan.fed_by.aside and plan.aside is None:
            raise HopError([Mistake("error", f"#{hopper.name} takes #{plan.fed_by.feeder}'s leftovers "
                                             f"through 2|, so it sets aside somewhere of its own: give it "
                                             "2> $folder, or the stack a default 2>", plan.fed_by.line)])
