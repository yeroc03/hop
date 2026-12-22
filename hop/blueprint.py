"""hopper's rules, as reading and writing compose files needs them, in one place.

What a hopper is comes from hopper itself, ``hopper.spec`` (the submodule in
external/hopper): the settings that give a hopper its shape, how the process
and postprocess settings split into commands, what each setting can be, where
a hopper's folders are, move's rules. This module is where hop meets
it: settings as compose writes them, which may hold a variable compose hasn't
filled in yet, and how a value is written there.
"""
from __future__ import annotations

import re
from typing import Mapping

from hopper.spec import contract, folders, move, settings
from hopper.spec import rules as hopper_rules
from hopper.spec.contract import ContractError

# The settings hop reads and writes: the seven that give a hopper its
# shape (the contract's), the workspace among them, which hop sets for
# a hopper fed from a chain folder.
NAME = contract.NAME
INPUT = contract.INPUT
OUTPUT = contract.OUTPUT
UNPROCESSED = contract.UNPROCESSED
WORKSPACE = contract.WORKSPACE
PROCESS = contract.PROCESS
POSTPROCESS = contract.POSTPROCESS
SETTINGS = contract.SHAPE

# hopper's own folder in each share: <share>/.hopper/<name> is a hopper's workspace.
WORKSPACE_FOLDER = folders.WORKSPACE_FOLDER

# Where hopper looks inside its container.
DATA_DIR = "/data"
DOCKER_SOCKET = "/var/run/docker.sock"

# The images hopper ships: a hopper, and a group's web UI.
HOPPER_IMAGE = "hopper"
WEB_IMAGE = "hopper-stack"         # the stack's web UI (github.com/yeroc03/hopper-stack)
WEB_IMAGES = (WEB_IMAGE, "hopper-web")     # and what it was called until hopper 0.15.0

# Where the stack's processors and postprocessors are: two stack variables, each a
# Gitea organization's address (PROCESSORS=http://gitea.home.lan/hopper-processor),
# the names hopper-yard's own settings for its catalogs take too. A source from one
# is written through its variable: ${PROCESSORS}/filebot.git@v1.3.
PROCESSORS = "PROCESSORS"
POSTPROCESSORS = "POSTPROCESSORS"
THROUGH_VARIABLE = re.compile(r"\$\{(?P<variable>[A-Z][A-Z0-9_]*)\}/(?P<name>[A-Za-z0-9._-]+?)(\.git)?/?")


def in_organization(variable: str, name: str, ref: str | None = None) -> str:
    """A repository's address through its organization's variable: ${PROCESSORS}/filebot.git@v1."""
    return f"${{{variable}}}/{name}.git" + (f"@{ref}" if ref else "")


def organization_of(address: str | None) -> tuple[str, str] | None:
    """(variable, name) for an address written through an organization's variable
    (${PROCESSORS}/filebot.git: PROCESSORS, filebot); None for any other."""
    found = THROUGH_VARIABLE.fullmatch(address or "")
    return (found["variable"], found["name"]) if found else None

# What a hopper (and the group's web UI) reads from the stack's env file, beside
# its HOPPER_ settings: (name, what it's for, needed, secret).
CONTAINER_VARIABLES = (
    ("PUID", "the user every hopper and the web UI run as (id -u on the NAS)", True, False),
    ("PGID", "their group (id -g on the NAS)", True, False),
    ("TZ", "the time zone for times in logs and job names (America/New_York)", False, False),
    ("APPRISE_URLS", "where hopper's messages go, as Apprise URLs (gotify://HOST/TOKEN); "
                     "the notify step needs it", False, True),
    ("APPRISE_URGENT_URLS", "where failures go instead, when it's set: the same places at a "
                            "higher priority (gotify://HOST/TOKEN?priority=high), or others",
     False, True),
    ("YARD_URL", "hopper-yard's address: the stack's web UI links back here", False, False),
    ("HOPPER_GIT_TOKEN", "a read-only Gitea token for processors and postprocessors in "
                         "private repositories; only hoppers that name one use it", False, True),
)


def is_secret(name: str) -> bool:
    """A HOPPER_ name hopper reads as a secret, never a setting: it belongs in the
    stack's env file, where every other HOPPER_ name is refused."""
    return name in settings.SECRETS


def setting_problem(name: str, value: str) -> str | None:
    """What hopper says is wrong with a value for one of the settings that tune it
    (HOPPER_STAGING=teleport), or None. A blank one is wrong too: hopper reads it as unset."""
    return settings.problem(name, value)


# hopper's own steps: built in (delete, cleanup) and in its library (notify ...).
OWN_STEPS = contract.BUILT_IN_STEPS + contract.LIBRARY_STEPS

NOTIFY_STEP = "notify"
DELETE_STEP = "delete"          # removes the job's originals from the input folder, once placed

# hopper's move (also copy, cp, mv and rename): its rules, the files then where they go.
MOVE_WORDS = contract.MOVE_NAMES
ALL = contract.ALL
NONE = contract.NONE
Rule, move_rules, write_move = move.Rule, move.rules, move.write
is_template, chosen_branches, named_branches = move.is_template, move.chosen_branches, move.branches
DEFAULT_TEMPLATE = move.DEFAULT_TEMPLATE    # where move puts a file no destination names
parse_rules, RuleError = hopper_rules.parse, hopper_rules.RuleError       # the rules checked, as hopper reads them
CLASH_STEP = "clash"            # places a clash under another name, by rules like move's


def fill_in_defaults(given: Mapping[str, str | None]) -> dict[str, str]:
    """The HOPPER_ settings a hopper actually runs with, from the ones compose gives it.

    A blank or missing setting gets hopper's default, and a relative folder is
    placed where hopper puts it, beside the input folder. Folders come back as
    absolute paths when the input is known (hopper.spec.folders).
    """
    filled = {key: value for key, value in given.items() if value is not None and value.strip()}
    filled.setdefault(OUTPUT, folders.OUTPUT)
    filled.setdefault(UNPROCESSED, folders.UNPROCESSED)
    filled.setdefault(WORKSPACE, folders.default_workspace(filled.get(NAME, "")))
    filled.setdefault(PROCESS, contract.MOVE)
    if INPUT in filled:
        for key in (OUTPUT, UNPROCESSED, WORKSPACE):
            filled[key] = folders.beside(filled[INPUT], filled[key])
    return filled


def is_absolute(path: str) -> bool:
    """An absolute path, counting one that starts with a compose variable
    (${MOVIES}/sorted): compose fills it in before hopper sees it."""
    return folders.is_absolute(path)


def read_process(text: str) -> contract.Command:
    """HOPPER_PROCESS as hopper reads it (raises ContractError when hopper wouldn't)."""
    return through_compose(text, lambda filled: (contract.read_process(filled),))[0]


def read_postprocess(text: str | None) -> tuple[contract.Command, ...]:
    """HOPPER_POSTPROCESS as hopper reads it: unset or none is no steps (raises
    ContractError when hopper wouldn't read it)."""
    return through_compose(text or "", contract.read_postprocess)


# Compose fills in its variables before hopper sees a setting, so a source in the file
# can start with one (${PROCESSORS}/filebot.git): read as what it stands for,
# an address when what follows is a repository's (.git), else a path, and then
# written back as it was.
COMPOSE_VARIABLE = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*")


def through_compose(text: str, read) -> tuple[contract.Command, ...]:
    found: list[tuple[str, str]] = []

    def stand_in(match: re.Match) -> str:
        if match.group(0).startswith("$$"):
            return match.group(0)
        starts_word = match.start() == 0 or text[match.start() - 1] in " \t\n;'\""
        rest = re.match(r"[^\s;]*", text[match.end():]).group(0)
        if not starts_word:
            mark = f"composevar{len(found)}"
        elif ".git" in rest:
            mark = f"https://composevar{len(found)}"
        else:
            mark = f"/composevar{len(found)}"
        found.append((mark, match.group(0)))
        return mark

    filled = COMPOSE_VARIABLE.sub(stand_in, text)
    if not found:
        return read(text)

    def back(value: str | None) -> str | None:
        for mark, variable in sorted(found, key=lambda pair: -len(pair[0])):
            value = value.replace(mark, variable) if value is not None else None
        return value

    return tuple(contract.Command(contract.Source(c.source.kind, back(c.source.where), back(c.source.ref)),
                                  tuple(back(a) for a in c.arguments), c.written)
                 for c in read(filled))


def same_meaning(setting: str, old: str | None, new: str | None) -> bool:
    """Whether hopper would read two values of a setting the same way.

    Blank and unset are the same. The process and postprocess settings are
    compared command by command, so '"{ny} {vf}"' and "'{ny} {vf}'" are the
    same argument; everything else must match exactly.
    """
    old = old if old is not None and old.strip() else None
    new = new if new is not None and new.strip() else None
    if old is None or new is None:
        return old is new
    try:
        if setting == PROCESS:
            return read_process(old) == read_process(new)
        if setting == POSTPROCESS:
            return read_postprocess(old) == read_postprocess(new)
    except ContractError:
        pass                    # a value hopper can't read is only the same as itself
    return old == new


def name_problem(name: str | None) -> str | None:
    """What's wrong with a hopper's name, or None if hopper accepts it."""
    return contract.name_problem(name)


def quote(token: str) -> str:
    """A word as hopper's settings split it, quoted only when it has to be."""
    return '""' if token == "" else contract.quote(token)


def with_step(postprocess: str | None, step: str) -> str:
    """HOPPER_POSTPROCESS with one more step at the end, as hopper reads it: unset or
    none (no steps) is replaced, several steps are written one a line."""
    text = (postprocess or "").strip()
    try:
        steps = contract.split_commands(text)
    except ContractError:
        steps = None
    if not text or steps == [[NONE]]:
        return step
    if steps and len(steps) > 1:            # several: one a line, as the owner writes them
        return "\n".join([" ".join(quote(word) for word in words) + ";" for words in steps] + [step])
    return f"{text.rstrip(';').rstrip()}; {step}"
