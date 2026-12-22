"""Exchange: a stack as JSON, the form one program hands another (hopper's docs/stack.md).

hopper's spec says what the JSON is and reads and writes it (``hopper.spec.stack``). Here is
what lies between that and a compose file.

**From compose** (``from_compose``) each hopper is gathered from its service: the env files it
reads, its environment over them, compose's variables filled in. What isn't one of hopper's own
settings may be a secret, and nobody can tell from outside which ones are. So a variable there
keeps its name, ``${GOTIFY_TOKEN}``, and its value never leaves the env file.

**To compose** (``to_compose``) a file is written as for a new stack (``templates``), with a
service for each hopper. The share it mounts isn't in the JSON, so it's worked out from its
folders. Settings that are hopper's defaults aren't written: the JSON has every one, a
compose file only what was chosen.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Mapping

from hopper.spec import contract, folders, settings
from hopper.spec import stack as spec
from hopper.spec.contract import ContractError

from . import blueprint, edits, templates
from .compose import ComposeError, ComposeFile, image_name, project_name_problem
from .language.build import for_compose
from .language.checks import read_values
from .model import Hopper, Mount, without_trailing_slash
from .templates import DEFAULT_SETUP, Setup
from .variables import Unset, fill, names, parts, refer

DOT_ENV = ".env"                                    # fills in compose's variables; no container reads it
PLAIN = ("PUID", "PGID", "TZ")                      # what a hopper reads from its env file, no secret
KNOWN = tuple(name for name, *_ in blueprint.CONTAINER_VARIABLES if name != "YARD_URL")     # all it reads there
A_DOLLAR = re.compile(r"\$(?!\{[A-Za-z_][A-Za-z0-9_]*\})")
A_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ExchangeError(Exception):
    """This stack can't be said in the other form. The message says why, and of which hopper."""


@dataclass(frozen=True)
class Env:
    """What the env files around a compose file say, each by the name the stack has for it."""
    files: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    instead: Mapping[str, str] | None = None        # one file given in place of them all

    @classmethod
    def beside(cls, folder: Path, compose: ComposeFile) -> Env:
        """The ones in the compose file's own folder: compose's .env, and what the services read."""
        wanted = {DOT_ENV} | {name for service in compose.service_names() for name in compose.env_files(service)}
        return cls({name: read_values([folder / name]) for name in wanted if (folder / name).is_file()})

    @classmethod
    def of_file(cls, path: Path) -> Env:
        """One file for all of them."""
        return cls(instead=read_values([path]))

    def gives(self, wanted: list[str]) -> dict[str, str]:
        """What a container reading these env files is given."""
        if self.instead is not None:
            return dict(self.instead) if wanted else {}
        return {name: value for file in wanted for name, value in self.files.get(file, {}).items()}

    def all(self) -> dict[str, str]:
        """Everything in them, for what's only drawn or checked."""
        return self.fills([name for name in self.files if name != DOT_ENV])

    def fills(self, wanted: list[str]) -> dict[str, str]:
        """What compose fills ${NAMES} in with, for a service reading these."""
        return {**self.files.get(DOT_ENV, {}), **(self.instead or {}), **self.gives(wanted)}


# -- from compose --------------------------------------------------------------------------------

def from_compose(compose: ComposeFile, env: Env = Env()) -> tuple[spec.Stack, list[str]]:
    """The stack a compose file holds, and what the JSON has no place for, in words. Raises
    ExchangeError."""
    name = compose.name()
    problem = project_name_problem(name)
    if problem:
        raise ExchangeError(problem)
    services = [service for service in compose.service_names() if blueprint.NAME in compose.environment(service)]
    if not services:
        raise ExchangeError("there's no hopper in it (a service with a HOPPER_NAME)")
    hoppers, notes = [], []
    for service in services:
        try:
            hopper = _hopper(compose, service, name, env)
            spec.item(hopper)                               # raises for what hopper wouldn't take
        except ContractError as error:
            said = str(error)
            raise ExchangeError(said if said.startswith(f"{service}: ") else f"{service}: {said}") from None
        hoppers.append(hopper)
        notes += _unsaid_mounts(compose, service, hopper, env)
    return spec.Stack(name, tuple(hoppers)), _unsaid_variables(compose, services, env) + notes


def _hopper(compose: ComposeFile, service: str, stack: str, env: Env) -> contract.Hopper:
    files = compose.env_files(service)
    values = env.fills(files)
    given = {}
    for name, value in env.gives(files).items():
        if _is_a_setting(name) or name in PLAIN:
            given[name] = value
        elif name in KNOWN and value.strip():
            given[name] = f"${{{name}}}"
    for name, written in compose.environment(service).items():
        written = f"${{{name}}}" if written is None else written        # NAME alone: compose passes its own on
        if _is_a_setting(name) or name in PLAIN:
            given[name] = _filled(name, written, values)
        else:
            given[name] = _referred(name, written, values)
    hopper = contract.read({name: value for name, value in given.items() if value.strip()})
    docker = {"image": _filled("its image", compose.image(service), values),
              "data": _data_root(compose, service, stack, hopper.name, values),
              "env_file": files[0] if files else ""}
    return replace(hopper, docker={key: value for key, value in docker.items() if value})


def _is_a_setting(name: str) -> bool:
    """One of hopper's own, which the JSON has a value for; a secret of hopper's isn't."""
    return name.startswith("HOPPER_") and name not in settings.SECRETS


def _filled(name: str, written: str, values: Mapping[str, str]) -> str:
    try:
        return fill(written, values)
    except Unset as error:
        raise ContractError(f"{name} needs {error.name}, and no env file gives it a value") from None


def _referred(name: str, written: str, values: Mapping[str, str]) -> str:
    """A value that may hold a secret: its variables by name."""
    if "${" in "".join(part if isinstance(part, str) else "\0" for part in parts(written)):
        raise ContractError(f"{name} has a ${{ of its own, which in the JSON would name a variable")
    return refer(written, values)


def _data_root(compose: ComposeFile, service: str, stack: str, name: str, values: Mapping[str, str]) -> str:
    """The folder the hoppers' data folders are in, when this one's is where they go:
    <it>/<stack>/<hopper>/data."""
    for source, target in compose.volumes(service):
        if target == blueprint.DATA_DIR:
            folder = _filled("its data folder", source, values)
            return folder.removesuffix(f"/{stack}/{name}/data") if folder.endswith(f"/{stack}/{name}/data") else ""
    return ""


def _unsaid_mounts(compose: ComposeFile, service: str, hopper: contract.Hopper, env: Env) -> list[str]:
    """The mounts that a program writing the compose file again from the JSON wouldn't make."""
    values, found = env.fills(compose.env_files(service)), []
    where = folders.resolve(hopper)
    code = [command.source.where for command in (hopper.process, *hopper.postprocess)
            if command and command.source.kind == contract.PATH]
    needed = [PurePosixPath(path) for path in (where.input, where.output, where.unprocessed, where.workspace, *code)]
    for source, target in compose.volumes(service):
        source, target = (without_trailing_slash(_filled("a volume", path, values)) for path in (source, target))
        if target == blueprint.DOCKER_SOCKET:
            continue
        if target == blueprint.DATA_DIR:
            if "data" not in hopper.docker:
                found.append(f"{service}: its data folder, {source}, isn't in the JSON, which only has room for "
                             f"where they all are (<that>/<stack>/{hopper.name}/data)")
        elif source != target or not any(path.is_relative_to(source) for path in needed):
            found.append(f"{service}: {source} mounted at {target} isn't in the JSON")
    return found


def _unsaid_variables(compose: ComposeFile, services: list[str], env: Env) -> list[str]:
    """What an env file gives the hoppers beside what hopper reads itself: a processor's or a
    step's, or something of the file's own. Names, never values."""
    used = names(json.dumps(compose.content(), ensure_ascii=False, default=str))
    found = {}
    for service in services:
        files = compose.env_files(service)
        said = compose.environment(service)
        for name in env.gives(files):
            if name not in used and name not in said and name not in KNOWN and not name.startswith("HOPPER_"):
                found.setdefault(files[0], []).append(name)
    return [f"the JSON leaves {', '.join(dict.fromkeys(more))} to {file}, which it names (docker.env_file)"
            for file, more in found.items()]


# -- to compose ----------------------------------------------------------------------------------

def to_compose(stack: spec.Stack, setup: Setup = DEFAULT_SETUP) -> str:
    """The compose file for a stack: what templates writes for a new one, with these hoppers.
    setup says what the JSON doesn't. Raises ExchangeError."""
    first = next((hopper.docker for hopper in stack.hoppers if hopper.docker), {})
    setup = _setup(setup, first)
    try:
        new = edits.new_stack(stack.name, f"{stack.name}.yaml", setup)
        compose = ComposeFile(new.source)
        shares = _shares(stack.hoppers)
        for hopper in stack.hoppers:
            _add(compose, hopper, stack.name, shares[hopper.name], _setup(setup, hopper.docker))
    except (edits.EditError, ComposeError) as error:
        raise ExchangeError(str(error)) from None
    return compose.text()


def _setup(setup: Setup, docker: Mapping[str, str]) -> Setup:
    image = docker.get("image")
    return replace(setup, hoppers_folder=docker.get("data") or setup.hoppers_folder,
                   env_file=docker.get("env_file") or setup.env_file, image=image or setup.image,
                   web_image=_web_image(image, setup.web_image) if image else setup.web_image)


def _web_image(image: str, web_image: str) -> str:
    """The web UI's image, from the registry the hoppers' image comes from. Its tag is its own:
    hopper-stack is versioned apart from hopper."""
    if image_name(image) != blueprint.HOPPER_IMAGE:
        return web_image
    where, slash, _ = image.rpartition("/")
    return where + slash + web_image.rpartition("/")[2]


def _add(compose: ComposeFile, hopper: contract.Hopper, stack: str, shares: list[str], setup: Setup) -> None:
    where = folders.resolve(hopper)
    said = contract.environment(hopper)
    fed_from_a_chain = folders.chain(where.input) is not None
    new = Hopper(hopper.name, where.input, where.output, where.unprocessed,
                 where.workspace if hopper.workspace or fed_from_a_chain else None,
                 for_compose(said.get(contract.PROCESS, contract.MOVE)),
                 for_compose(said[contract.POSTPROCESS]) if hopper.postprocess else None, service=hopper.name)
    new.mounts = [Mount(blueprint.DOCKER_SOCKET, blueprint.DOCKER_SOCKET),
                  Mount(templates.data_folder(setup, stack, hopper.name), blueprint.DATA_DIR),
                  *(Mount(share, share) for share in shares)]
    for code in sorted(new.code_folders):
        if not any(PurePosixPath(code).is_relative_to(share) for share in shares):
            new.mounts.append(Mount(code, code))
    templates.add_hopper_service(compose, new, setup)
    for name, value in hopper.settings.items():
        setting = settings.BY_VARIABLE.get(name)
        if setting is not None and setting.read(value, name) == setting.default:
            continue
        if name in KNOWN and value == f"${{{name}}}":
            continue                                        # the env file gives it, by that name
        compose.set_variable(hopper.name, name, _as_compose(value))


def _as_compose(value: str) -> str:
    """A value from the JSON for compose to read: a variable it names has to have a value, and
    any other $ is a dollar sign."""
    return A_REFERENCE.sub(r"${\1:?set \1}", A_DOLLAR.sub("$$", value))


# -- the shares ------------------------------------------------------------------------------------

SYNOLOGY = re.compile(r"/volume\d+/[^/]+")


def _shares(hoppers: tuple[contract.Hopper, ...]) -> dict[str, list[str]]:
    """What each hopper mounts: the share its folders are in, one mount for all of them, since
    files move between them by rename. On a Synology a share is /volume2/movies. Anywhere
    else it's the folder that holds them all, or a wider one another hopper of the stack
    mounts, so that two of them never see one folder through two mounts."""
    found = {}
    for hopper in hoppers:
        where = folders.resolve(hopper)
        paths = [where.input, where.output, where.unprocessed, where.workspace]
        shares = {match.group() for path in paths if (match := SYNOLOGY.match(path))}
        if not shares or not all(SYNOLOGY.match(path) for path in paths):
            shares = {_common([str(PurePosixPath(path).parent) for path in paths])}
        if "/" in shares:                                   # nothing holds them all: checks will say so
            shares = {str(PurePosixPath(path).parent) for path in paths}
        found[hopper.name] = shares
    every = {share for shares in found.values() for share in shares}

    def widest(share: str) -> str:
        return min((other for other in every if PurePosixPath(share).is_relative_to(other)), key=len)
    return {name: sorted({widest(share) for share in shares}) for name, shares in found.items()}


def _common(paths: list[str]) -> str:
    every = [PurePosixPath(path) for path in paths]
    return str(next(folder for folder in (every[0], *every[0].parents)
                    if all(path.is_relative_to(folder) for path in every)))
