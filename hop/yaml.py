"""yaml: a compose file read into a .stack, and a .stack written into one.

One table goes both ways: a field of a hopper's item, and what it is in its service.

    input, output, unprocessed, workspace       HOPPER_INPUT ... HOPPER_WORKSPACE
    process, postprocess                        HOPPER_PROCESS and HOPPER_POSTPROCESS, as command lines
    preprocess.quiet_seconds and the like       hopper's settings, by hopper.spec.settings
    environment.TOPDF_KEY                       any other variable
    docker.image, docker.mem_limit ...          a key of the service itself

Two things aren't in it. A variable is written out wherever it's used, ${BOOKS:-/volume2/books}: a .stack has
its name there, and its default once, in ``variables``. And what a hopper mounts follows from its folders (mounts.py).

``read`` gives the .stack, what only the file says (each hopper's service, what it mounts), and what's wrong. Some
of that hopper would refuse. The rest is only something a .stack has no way to say: the file is right, and stays.

``write`` makes a new file, or writes into one that's there: that's read too, the two are compared by the table,
and the values that differ are set. So a file whose stack is the same comes back byte for byte, and what a .stack
has no place for (comments, layout, another service) is never touched.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any, Iterator, Mapping

from hopper.spec import contract, design, folders, settings
from hopper.spec.contract import ContractError
from hopper.spec.design import FOLDERS, Design, known_values

from . import blueprint, templates
from .compose import ComposeFile, image_name, project_name_problem
from .language.mistakes import Mistake
from .mounts import code_of, is_in, mounts, places
from .mounts import problems as wrong_mounts
from .rules import Problem
from .templates import DEFAULT_SETUP, Setup
from .variables import Unsayable, Variable, by_name, names, parts, spelled

Item = dict[str, Any]
PLACES = dict(zip((contract.INPUT, contract.OUTPUT, contract.UNPROCESSED, contract.WORKSPACE), FOLDERS))
SHAPE = {**PLACES, contract.PROCESS: "process", contract.POSTPROCESS: "postprocess"}      # what a form has of a hopper
MOVE = {"kind": contract.STANDARD, "name": contract.MOVE}                                 # what it runs when nobody says
OURS, UNATTACHED = "x-hopper-yard", "unattached_folders"    # the part of the file that's ours: compose reads no x-...


# -- reading -------------------------------------------------------------------------------------------

@dataclass
class Found:
    """A compose file, read."""
    compose: ComposeFile
    design: Design
    services: dict[str, str] = field(default_factory=dict)          # each hopper's service, by the hopper's name
    shares: dict[str, list[str]] = field(default_factory=dict)      # the shares it mounts, in the .stack's words
    data: dict[str, str] = field(default_factory=dict)              # and the folder that has its data
    web_ui: str | None = None                                       # the service that is the stack's web page
    others: list[str] = field(default_factory=list)                 # the services that are no part of the stack
    rest: list[str] = field(default_factory=list)                   # and what else the file has (networks)
    wrong: list[Problem] = field(default_factory=list)              # what hopper or compose would refuse
    unsayable: list[Problem] = field(default_factory=list)          # what a .stack has no way to say

    @cached_property
    def words(self) -> dict[str, str]:
        """Each of the stack's variables as the file has it: ${BOOKS:-/volume2/books}."""
        return as_the_file_writes_them(self.compose, self.design)

    def spelled(self, text: str) -> str:
        """A text of the stack's in the file's words."""
        return spelled(text, self.words)

    @property
    def said(self) -> list[Mistake]:
        """What there is to say when something else is made of it."""
        others = [*self.others, *self.rest]
        notes = [f"{', '.join(others)}: no part of a hopper, so not in the .stack"] if others else []
        return [Mistake("error", one.message) for one in (*self.wrong, *self.unsayable)] + [Mistake("note", note) for note in notes]


def read(text: str) -> Found:
    """The stack in a compose file. Raises ComposeError when it isn't YAML."""
    return Reader(ComposeFile(text)).run()


class Reader:
    def __init__(self, compose: ComposeFile):
        self.compose = compose
        self.name = compose.name() or ""
        self.variables: dict[str, str | None] = {}
        self.refused: list[Problem] = []
        self.unsayable: list[Problem] = []

    def run(self) -> Found:
        services = self.compose.service_names()
        problem = project_name_problem(self.compose.name())
        if problem:
            self.refused.append(Problem(problem))
        hoppers = self.hoppers()
        named = [service for service in services if contract.NAME in self.compose.environment(service)]
        if not named:
            self.unsayable.append(Problem("there's no hopper in it (a service with a HOPPER_NAME)"))
        for service in hoppers.values():
            self.defaults(self.compose.service(service))
        items = tuple(self.hopper(name, service) for name, service in hoppers.items())
        loose = tuple(self.text(str(folder), UNATTACHED, []) for folder in ours(self.compose).get(UNATTACHED, []))
        web_ui = [service for service in services if is_web_ui(self.compose, service)]
        others = [service for service in services if service not in (*named, *web_ui[:1])]
        whole = [key for key in self.compose.content() if key not in ("name", "services", "version") and not key.startswith("x-")]
        return Found(self.compose, Design(self.name, items, self.variables, loose), hoppers,
                     {item["name"]: self.shares(hoppers[item["name"]], item) for item in items},
                     {name: as_named(source).rstrip("/") for name, service in hoppers.items()
                      for source, target in self.compose.volumes(service) if target.rstrip("/") == blueprint.DATA_DIR and source},
                     next(iter(web_ui), None), others, whole, self.refused, self.unsayable)

    def hoppers(self) -> dict[str, str]:
        """Each hopper's service, by the hopper's name."""
        found: dict[str, str] = {}
        for service in self.compose.service_names():
            environment = self.compose.environment(service)
            if contract.NAME not in environment:
                continue
            name = environment[contract.NAME]
            problem = contract.name_problem(name)
            if problem:
                self.refused.append(Problem(f"service {service}: {problem}"))
            elif name in found:
                self.refused.append(Problem(f"two hoppers are called {name}", [name]))
            else:
                found[name] = service
        return found

    def shares(self, service: str, item: Item) -> list[str]:
        """What a hopper mounts at its own path, as each share is, and not its code."""
        code = code_of(item)
        return [path for path in (as_named(source).rstrip("/") for source, target in self.compose.volumes(service) if is_a_share(source, target))
                if path not in code]

    # -- variables ---------------------------------------------------------------------------------

    def defaults(self, service: Item) -> None:
        """The variables a service uses, each with its default."""
        for variable in every_variable(service):
            try:
                default = variable.default()
            except Unsayable:
                continue                                    # said where it's used
            was = self.variables.setdefault(variable.name, default)
            if was is None:
                self.variables[variable.name] = default
            elif default is not None and default != was:
                self.no_words_for(f"{variable.name} has two defaults here, {was} and {default}, and a .stack has room for one", [])

    def no_words_for(self, message: str, hoppers: list[str]) -> None:
        if all(message != one.message for one in self.unsayable):
            self.unsayable.append(Problem(message, hoppers, level="warning"))

    def text(self, written: Any, where: str, hoppers: list[str]) -> Any:
        """What's written, its variables by name: a text, or anything with texts in it. One that can't be said is
        left as it is."""
        if isinstance(written, dict):
            return {str(key): self.text(one, where, hoppers) for key, one in written.items()}
        if isinstance(written, list):
            return [self.text(one, where, hoppers) for one in written]
        try:
            return by_name(written) if isinstance(written, str) else written
        except Unsayable as error:
            self.no_words_for(f"{where}: {error}", hoppers)
            return written

    # -- a hopper ----------------------------------------------------------------------------------

    def hopper(self, name: str, service: str) -> Item:
        """The hopper a service is."""
        item = self.item(name, self.compose.environment(service))
        docker = self.docker(service, item)
        return {**item, "docker": docker} if docker else item

    def item(self, name: str, environment: Mapping[str, str | None]) -> Item:
        """What a service's variables make of a hopper."""
        item: Item = {"name": name}
        limits: Item = {}                                   # a step's: every step has the same
        for variable, written in environment.items():
            if variable == contract.NAME or not_set(variable, written):
                continue
            try:
                self.setting(item, limits, variable, f"${{{variable}}}" if written is None else written)
            except Unsayable as error:
                self.no_words_for(f"{name}: {error}", [name])
            except ContractError as error:
                self.wrong(name, str(error))
        for step in item.get("postprocess", []):
            step.update(limits)
        if "process" in item and "kind" not in item["process"]:         # its limits, and hopper's own move
            item["process"] = {**MOVE, **item["process"]}
        return item

    def wrong(self, name: str, message: str) -> None:
        self.refused.append(Problem(f"{name}: {message}", [name]))

    def setting(self, item: Item, limits: Item, variable: str, written: str) -> None:
        """One variable of its service, put in its place. Raises for what has none."""
        try:
            text = by_name(written)
        except Unsayable as error:
            raise Unsayable(f"{variable}: {error}") from None
        setting = settings.BY_VARIABLE.get(variable)
        if variable in PLACES:
            item[PLACES[variable]] = text
        elif variable == contract.PROCESS:
            item["process"] = {**self.commands(item["name"], variable, text)[0], **item.get("process", {})}
        elif variable == contract.POSTPROCESS:
            steps = self.commands(item["name"], variable, text)
            if steps:
                item["postprocess"] = steps
        elif setting is None or setting.place == settings.CONTAINER:
            made_up = [name for name in design.VARIABLE.findall(text) if name not in names(written)]
            if made_up:
                raise Unsayable(f"{variable} has a ${{{made_up[0]}}} that isn't a variable, which a .stack would take for one")
            refused = unknown(variable, text)
            if refused:                                     # a secret's value hopper would take
                raise (Unsayable if variable in settings.SECRETS else ContractError)(refused)
            item.setdefault("environment", {})[variable] = text
        else:
            place = limits if setting.place == settings.POSTPROCESS else item.setdefault(setting.place, {})
            place[setting.key] = self.value(item["name"], setting, text)

    def value(self, name: str, setting: settings.Setting, text: str) -> Any:
        """A setting's value as the JSON has it. One that hopper would refuse is kept as text, and said."""
        if design.VARIABLE.search(text):
            if (setting.seconds or 1) > 1:
                raise Unsayable(f"{setting.variable} is a variable, in minutes, and a .stack counts seconds")
            return text
        problem = settings.problem(setting.variable, text)
        if problem:
            self.wrong(name, problem)
            return text
        found = setting.read(text.strip(), setting.variable)
        return list(found) if isinstance(found, tuple) else found * (setting.seconds or 1) if isinstance(found, int) else found

    def commands(self, name: str, variable: str, text: str) -> list[Item]:
        """The processor, or the steps. What hopper would refuse is kept in its own words, as the path of a folder
        that isn't there, and said."""
        try:
            lines = contract.split_commands(text.replace("\n", " ") if variable == contract.PROCESS else text, variable)
            found = [self.command(words) for words in lines]
            as_hopper_sees = [[stand_in(one), *one.get("arguments", [])] for one in found]
            if variable == contract.PROCESS:
                if len(lines) != 1:
                    raise ContractError(f"it's one processor and its arguments, not {text!r}")
                contract.process_command(as_hopper_sees[0])
            elif lines == [[contract.NONE]]:
                return []
            else:
                contract.step_commands(as_hopper_sees)
            return found
        except ContractError as error:
            self.wrong(name, f"{variable}: {str(error).removeprefix(f'{variable}: ')}")
            return [{"kind": contract.PATH, "location": " ".join(text.split())}]

    def command(self, words: list[str]) -> Item:
        source, *arguments = words
        if "/" not in source:
            where = {"kind": contract.STANDARD, "name": source}
        else:
            where = {"kind": contract.PATH if self.is_path(source) else contract.GIT, "location": source}
        return {**where, "arguments": arguments} if arguments else where

    def is_path(self, source: str) -> bool:
        """Whether a source is a folder, or a repository's address. When it begins with a variable its default
        says, and without one the .git that only an address has."""
        variable = design.VARIABLE.match(source)
        begins = self.variables.get(variable[1]) if variable else source
        return begins.startswith("/") if begins else ".git" not in source

    # -- its container -------------------------------------------------------------------------------

    def docker(self, service: str, item: Item) -> Item:
        """The keys of its service, but for what hop writes by itself."""
        usual = templates.usual(self.name, item["name"])
        found = {key: self.text(value, f"{item['name']}'s {key}", [item["name"]]) for key, value in self.compose.service(service).items()
                 if key not in ("environment", "volumes", "env_file") and value != usual.get(key)}
        files = self.compose.env_files(service)
        if files:
            found["env_file"] = files[0] if len(files) == 1 else files
        paths, more = needed(item, self.variables), []
        for written, (source, target) in zip(self.compose.volumes_as_written(service), self.compose.volumes(service)):
            source, target = (self.text(path, f"{item['name']}'s volumes", [item["name"]]).rstrip("/") for path in (source, target))
            root = source.removesuffix(f"/{self.name}/{item['name']}/data")
            if target == blueprint.DATA_DIR and root != source:
                found["data"] = root
            elif target != blueprint.DOCKER_SOCKET and (source != target or not any(is_in(path, source, self.variables) for path in paths)):
                more.append(self.text(written, f"{item['name']}'s volumes", [item["name"]]))
        return {**found, "volumes": more} if more else found


def typed(stack: Design, name: str, given: Mapping[str, str | None]) -> tuple[Design, list[Problem]]:
    """The stack with some of a hopper's folders, its processor or its steps typed again, each in compose's words by its
    variable (blank or None: it's left to hopper), and what's wrong with them."""
    reader = Reader(ComposeFile(""))
    reader.variables = dict(stack.variables)
    reader.defaults(dict(given))
    said = reader.item(name, {variable: text for variable, text in given.items() if text is not None})
    was = next(item for item in stack.hoppers if item["name"] == name)
    changed = {SHAPE[variable] for variable in given}
    item = {**{key: value for key, value in was.items() if key not in changed}, **{key: said[key] for key in changed if key in said}}
    if "process" in changed and (limits := limits_of(was.get("process", {}), settings.PROCESS)):
        item["process"] = {**MOVE, **limits, **said.get("process", {})}
    if "postprocess" in item:
        steps, limits = item["postprocess"], limits_of(was.get("postprocess", [{}])[0], settings.POSTPROCESS)
        item["postprocess"] = [{**step, **limits} for step in steps]
    return replace(stack, hoppers=tuple(item if one is was else one for one in stack.hoppers), variables=reader.variables), \
        [*reader.refused, *reader.unsayable]


def limits_of(said: Item, place: str) -> Item:
    """The settings of hopper's that a command has: its timeout, say."""
    return {setting.key: said[setting.key] for setting in settings.of(place) if setting.key in said}


def unknown(variable: str, text: str) -> str | None:
    """What hopper says of a variable that's named as one of its settings and isn't, or of a secret's value."""
    try:
        design.write(Design("s", ({"name": "a", "environment": {variable: text}},)))
    except ContractError as error:
        return str(error).removeprefix("a: environment: ")
    return None


def needed(item: Item, known: Mapping[str, str | None]) -> list[str]:
    """Every path a hopper has to see."""
    return [*places(item, known).values(), *code_of(item)]


def not_set(variable: str, written: str | None) -> bool:
    """Blank is unset, for a setting of hopper's."""
    return written is not None and not written.strip() and (variable in contract.SHAPE or variable in settings.BY_VARIABLE)


def stand_in(command: Item) -> str:
    """A command's source as hopper could see it, whatever the variable it begins with is."""
    source = command.get("name") or command["location"]
    return ("https://" if command["kind"] == contract.GIT else "/") + source if source.startswith("$") else source


def is_web_ui(compose: ComposeFile, service: str) -> bool:
    return image_name(compose.image(service)) in blueprint.WEB_IMAGES


def ours(compose: ComposeFile) -> Item:
    return compose.content().get(OURS) or {}


def is_a_share(source: str, target: str) -> bool:
    return bool(source) and source.rstrip("/") == target.rstrip("/") and target != blueprint.DOCKER_SOCKET


def mount_problems(file: Found, values: Mapping[str, str]) -> list[Problem]:
    """What's wrong with what the hoppers of a compose file mount. values are its env files'."""
    compose, found, known = file.compose, [], known_values(file.design, values)
    for item in file.design.hoppers:
        volumes = [(as_named(source), as_named(target)) for source, target in compose.volumes(file.services[item["name"]])]
        found += wrong_mounts(item, volumes, known)
    return found


def as_named(written: str) -> str:
    try:
        return by_name(written)
    except Unsayable:
        return written


# -- the table, the other way --------------------------------------------------------------------------

def variables_of(item: Item) -> dict[str, str]:
    """A hopper's item as the variables of its service, in the .stack's words."""
    process, steps = item.get("process", {}), item.get("postprocess", [])
    found = {contract.NAME: item["name"]}
    found |= {variable: item[key] for variable, key in PLACES.items() if item.get(key)}
    if process:
        found[contract.PROCESS] = process_line(process)
    if steps:
        found[contract.POSTPROCESS] = steps_lines(steps)
    for place, said in ((settings.PREPROCESS, item.get("preprocess", {})), (settings.PROCESS, process), (settings.POSTPROCESS, steps[0] if steps else {})):
        found |= {setting.variable: as_text(setting, said[setting.key]) for setting in settings.of(place) if setting.key in said}
    return found | item.get("environment", {})


def as_text(setting: settings.Setting, value: Any) -> str:
    if isinstance(value, int):
        value = value // (setting.seconds or 1)
    return " ".join(value) if isinstance(value, list) else str(value)


def command_line(said: Item) -> str:
    """A processor or a step as one of hopper's command lines, quoted only where its split needs it."""
    return " ".join(blueprint.quote(word) for word in (said.get("name") or said["location"], *said.get("arguments", [])))


def process_line(said: Item) -> str:
    """move's rules one a line."""
    if said.get("name", contract.ALL) not in contract.WHOLE:
        return blueprint.write_move(said["name"], blueprint.move_rules(said.get("arguments", [])))
    return command_line(said)


def steps_lines(steps: list[Item]) -> str:
    """One a line, as the owner writes them, but for a delete after a single other."""
    lines = [command_line(step) for step in steps]
    return ("; " if len(lines) == 2 and lines[1] == blueprint.DELETE_STEP else ";\n").join(lines)


# -- writing -------------------------------------------------------------------------------------------

def write(wanted: Design, onto: str | None = None, setup: Setup = DEFAULT_SETUP, web_ui: bool = False, made_from: str = "") -> str:
    """The stack as a compose file: a new one, or the one that's there (onto) with what differs changed. setup has
    what only a compose file says, for the hoppers that are new in it. web_ui adds hopper-stack, if it isn't there."""
    compose = ComposeFile(templates.new_file(wanted.name, made_from) if onto is None else onto)
    return Writer(compose, wanted, setup).run(web_ui)


class Writer:
    def __init__(self, compose: ComposeFile, wanted: Design, setup: Setup):
        self.compose, self.wanted, self.setup = compose, wanted, setup
        found = Reader(compose).run()
        self.there, self.service, self.words_there = found.design, found.services, found.words
        self.words = {name: self.words_there[name] if name in self.words_there and default == self.there.variables[name]
                      else in_new_words(name, default) for name, default in wanted.variables.items()}

    def run(self, web_ui: bool) -> str:
        was = {item["name"]: item for item in self.there.hoppers}
        if self.wanted.name and self.wanted.name != self.there.name:
            self.compose.set_name(self.wanted.name)
        for name in was.keys() - {item["name"] for item in self.wanted.hoppers}:
            self.compose.remove_service(self.service[name])
        if web_ui and not any(is_web_ui(self.compose, service) for service in self.compose.service_names()):
            docker = next((item["docker"] for item in self.wanted.hoppers if item.get("docker")), {})
            self.compose.add_service("web-ui", templates.web_ui(self.wanted.name, self.set_up_for(docker)))
            if isinstance(docker.get("env_file"), list):
                self.compose.set_key("web-ui", "env_file", self.whole(docker["env_file"]))
        for item in self.wanted.hoppers:
            if item["name"] in was:
                self.change(self.service[item["name"]], was[item["name"]], item)
            else:
                self.add(item)
        self.loose_folders()
        return self.compose.text()

    def loose_folders(self) -> None:
        there = [spelled(folder, self.words_there) for folder in self.there.unattached_folders]
        wanted = [spelled(folder, self.words) for folder in self.wanted.unattached_folders]
        if there != wanted:
            more = {key: value for key, value in ours(self.compose).items() if key != UNATTACHED}
            self.compose.set_top(OURS, {**more, UNATTACHED: wanted} if wanted else more)

    # -- a hopper that's there ---------------------------------------------------------------------

    def change(self, service: str, was: Item, item: Item) -> None:
        if item.get("input") != was.get("input"):
            item = with_its_own_folders(item)
        before = {variable: in_words(variable, text, self.words_there) for variable, text in variables_of(was).items()}
        now = {variable: in_words(variable, text, self.words) for variable, text in variables_of(item).items()}
        for variable in before.keys() - now.keys():
            self.compose.set_variable(service, variable, None)
        for variable, text in now.items():
            if text != before.get(variable):
                self.compose.set_variable(service, variable, text)
        self.container(service, was.get("docker", {}), item.get("docker", {}))
        self.new_defaults(service)
        if needed(item, self.wanted.variables) != needed(was, self.there.variables):
            self.shares(service, was, item)

    def container(self, service: str, was: Item, docker: Item) -> None:
        """What the .stack says of its container, and the file doesn't. What a .stack leaves out stays."""
        for key, value in docker.items():
            if key not in ("data", "volumes") and value != was.get(key):
                self.compose.set_key(service, key, self.whole(value))
        for volume in docker.get("volumes", []):
            if volume not in was.get("volumes", []):
                self.compose.add_volume(service, self.whole(volume))
        if docker.get("data", was.get("data")) != was.get("data"):
            folder = templates.data_folder(self.set_up_for(docker), self.wanted.name, self.compose.environment(service)[contract.NAME])
            targets = [target for _, target in self.compose.volumes(service)]
            if blueprint.DATA_DIR in targets:
                self.compose.set_volume(service, targets.index(blueprint.DATA_DIR), f"{folder}:{blueprint.DATA_DIR}")
            else:
                self.compose.add_volume(service, f"{folder}:{blueprint.DATA_DIR}")

    def new_defaults(self, service: str) -> None:
        """A variable whose default is another now, wherever else its service has it."""
        changed = {words: self.words[name] for name, words in self.words_there.items() if self.words.get(name, words) != words}
        if not changed:
            return
        for number, volume in enumerate(self.compose.volumes_as_written(service)):
            if swapped(volume, changed) != volume:
                self.compose.set_volume(service, number, swapped(volume, changed))
        for key, value in self.compose.service(service).items():
            if key not in ("environment", "volumes") and swapped(value, changed) != value:
                self.compose.set_key(service, key, swapped(value, changed))

    def shares(self, service: str, was: Item, item: Item) -> None:
        """Its shares follow its folders. One it mounted for folders it no longer has is replaced where it was by the
        one they're in now, or taken out; one that's missing is added. One mounted for something else stays, and one whose
        folders are said in other words now (${TV}, not /volume2/tv) is too."""
        before, now = self.there.variables, {**self.there.variables, **self.wanted.variables}
        own = {number: as_named(source).rstrip("/") for number, (source, target) in enumerate(self.compose.volumes(service))
               if source.rstrip("/") == target.rstrip("/")}
        wanted = mounts(item, now)
        for share in wanted:
            for number, one in own.items():
                if share not in mounts(was, before) and one not in wanted and design.fill(one, now) == design.fill(share, now):
                    self.compose.set_volume(service, number, self.mount(share))
        missing = [share for share in wanted if not any(is_in(share, one, now) for one in own.values())]
        stale = [number for number, share in own.items() if any(is_in(path, share, before) for path in needed(was, before))
                 and not any(is_in(path, share, now) for path in needed(item, now))]
        for number, share in zip(stale, missing):
            self.compose.set_volume(service, number, self.mount(share))
        for number in reversed(stale[len(missing):]):
            self.compose.remove_volume(service, number)
        for share in missing[len(stale):]:
            self.compose.add_volume(service, self.mount(share))

    # -- a hopper that's new -------------------------------------------------------------------------

    def add(self, item: Item) -> None:
        """A new service: what every hopper of the owner's has, its settings, and what it mounts."""
        name, docker = item["name"], item.get("docker", {})
        service = templates.free_service(name, self.compose.service_names())
        self.compose.add_service(service, templates.hopper(service, name, self.wanted.name, self.set_up_for(docker)))
        for variable, text in variables_of(with_its_own_folders(item)).items():
            self.compose.set_variable(service, variable, in_words(variable, text, self.words))
        if any(str(volume).split(":")[1:2] == [blueprint.DATA_DIR] for volume in docker.get("volumes", [])):
            self.compose.remove_volume(service, 1)
        for share in mounts(item, self.wanted.variables):
            self.compose.add_volume(service, self.mount(share))
        written = {key: docker[key] for key in ("image", "data", "env_file") if isinstance(docker.get(key), str)}
        self.container(service, written, docker)

    def set_up_for(self, docker: Item) -> Setup:
        """The setup, with what a hopper's item says of its container."""
        said = {"image": docker.get("image"), "hoppers_folder": docker.get("data"), "env_file": docker.get("env_file")}
        return templates.with_images(self.setup, {key: self.whole(value) for key, value in said.items() if isinstance(value, str)})

    # -- words ---------------------------------------------------------------------------------------

    def mount(self, share: str) -> str:
        return f"{spelled(share, self.words)}:{spelled(share, self.words)}"

    def whole(self, value: Any) -> Any:
        """Anything the .stack has for docker, in compose's words."""
        if isinstance(value, dict):
            return {key: self.whole(one) for key, one in value.items()}
        if isinstance(value, list):
            return [self.whole(one) for one in value]
        return spelled(value, self.words) if isinstance(value, str) else value


def with_its_own_folders(item: Item) -> Item:
    """A hopper that another feeds, its own folders written out: one from before 0.12 would have them among the stack's."""
    watched = item.get("input")
    if folders.chain(watched) is None:
        return item
    return {"unprocessed": folders.beside(watched, folders.UNPROCESSED),
            "workspace": folders.beside(watched, folders.default_workspace(item["name"])), **item}


def in_words(variable: str, text: str, words: Mapping[str, str]) -> str:
    """The value of one of a service's variables, in compose's words. In a hopper's environment any ${NAME} is a
    variable, one the .stack doesn't list too."""
    if variable not in contract.SHAPE and variable not in settings.BY_VARIABLE:
        words = {**{name: in_new_words(name, None) for name in design.VARIABLE.findall(text)}, **words}
    return spelled(text, words)


def in_new_words(name: str, default: str | None) -> str:
    """A variable as compose has it. Without a default it has to have a value (:?), or compose would put nothing there.
    An organization's address goes without: what follows it is no source by itself, so hopper refuses to start."""
    if default is None:
        return f"${{{name}}}" if name in (blueprint.PROCESSORS, blueprint.POSTPROCESSORS) else f"${{{name}:?}}"
    return f"${{{name}:-{default.replace('$', '$$')}}}"


def as_the_file_writes_them(compose: ComposeFile, there: Design) -> dict[str, str]:
    """Each variable of the stack's as the file has it: with its default, where it's written with one."""
    found: dict[str, str] = {}
    for variable in every_variable(compose.content()):
        if variable.name in there.variables and (variable.name not in found or variable.how.endswith("-") and "-" not in found[variable.name]):
            found[variable.name] = variable.written()
    return found


def every_variable(value: Any) -> Iterator[Variable]:
    """Every variable in a compose file's content, or a part of it."""
    if isinstance(value, (dict, list)):
        for one in value.values() if isinstance(value, dict) else value:
            yield from every_variable(one)
    elif isinstance(value, str):
        yield from (part for part in parts(value) if isinstance(part, Variable))


def swapped(value: Any, changed: Mapping[str, str]) -> Any:
    """A part of a compose file with some of its words for others."""
    if isinstance(value, dict):
        return {key: swapped(one, changed) for key, one in value.items()}
    if isinstance(value, list):
        return [swapped(one, changed) for one in value]
    if isinstance(value, str):
        for old, new in changed.items():
            value = value.replace(old, new)
    return value
