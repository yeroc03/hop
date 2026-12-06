"""hopper's rules, as hopper-yard needs them, in one place.

Everything here is a copy of something hopper decides (hopper/config.py and
hopper/scripts.py, at the version in HOPPER_VERSION): the settings that give
a hopper its shape, what hopper uses for a setting left unset, where a
relative folder goes, how the process and postprocess settings split into
words, and which names a hopper may have.

When hopper is plugged in as a package, this module is the one that changes:
fill_in_defaults becomes hopper.config.load, split_steps becomes
hopper.config.split_commands. Nothing else in hopper-yard knows hopper's rules.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Mapping

HOPPER_VERSION = "0.7.0"        # the hopper these rules were copied from

# The settings hopper-yard reads and writes: the seven that give a hopper its
# shape on the board, and its workspace (not drawn), which hopper-yard sets
# for a hopper fed from a chain folder.
NAME = "HOPPER_NAME"
INPUT = "HOPPER_INPUT"
OUTPUT = "HOPPER_OUTPUT"
UNPROCESSED = "HOPPER_UNPROCESSED"
WORKSPACE = "HOPPER_WORKSPACE"
PROCESS = "HOPPER_PROCESS"
PROCESS_REPO = "HOPPER_PROCESS_REPO"
POSTPROCESS = "HOPPER_POSTPROCESS"
SETTINGS = (NAME, INPUT, OUTPUT, UNPROCESSED, WORKSPACE, PROCESS, PROCESS_REPO, POSTPROCESS)

# hopper's own folder in each share: <share>/.hopper/<name> is a hopper's workspace.
WORKSPACE_FOLDER = ".hopper"

# Where hopper looks inside its container.
DATA_DIR = "/data"
PROCESS_DIR = "/process"
POSTPROCESS_DIR = "/postprocess"
DOCKER_SOCKET = "/var/run/docker.sock"

# The images hopper ships: a hopper, and a group's web UI.
HOPPER_IMAGE = "hopper"
WEB_IMAGE = "hopper-web"

# The first word of HOPPER_PROCESS.
YOUR_MODULE_WORDS = (".", "process")                    # also process.<ext>
BUILT_IN_WORDS = ("move", "mv", "copy", "cp", "rename", "none", "null")

NAME_RULE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

# What a hopper (and the group's web UI) reads from the stack's env file, beside
# its HOPPER_ settings: (name, what it's for, needed, secret).
CONTAINER_VARIABLES = (
    ("PUID", "the user every hopper and the web UI run as (id -u on the NAS)", True, False),
    ("PGID", "their group (id -g on the NAS)", True, False),
    ("TZ", "the time zone for times in logs and job names (America/New_York)", False, False),
    ("APPRISE_URLS", "where hopper's messages go, as Apprise URLs (gotify://HOST/TOKEN); "
                     "the notify step needs it", False, True),
    ("YARD_URL", "hopper-yard's address: the stack's web UI links back here", False, False),
    ("HOPPER_GIT_TOKEN", "a read-only Gitea token for modules from git (HOPPER_PROCESS_REPO); "
                         "only hoppers with a repo use it", False, True),
)

# HOPPER_ names hopper reads from its environment as secrets, never as
# settings (hopper's config.SECRETS): they belong in the stack's env file,
# beside the group's other secrets, where every other HOPPER_ name is refused.
SECRETS = ("HOPPER_GIT_TOKEN",)


def is_secret(name: str) -> bool:
    return name in SECRETS
NOTIFY_STEP = "notify"
DELETE_STEP = "delete"          # removes the job's originals from the input folder, once placed
ALL_STEPS = "*"                 # every script in /postprocess

# hopper's move (also copy and rename): its rules, the files then where they go.
MOVE_WORDS = ("move", "mv", "copy", "cp", "rename")
NONE_WORDS = ("none", "null")
DEFAULT_TEMPLATE = "{parent}/{name}"        # where move puts a file no destination names


def fill_in_defaults(settings: Mapping[str, str | None]) -> dict[str, str]:
    """The HOPPER_ settings a hopper actually runs with, from the ones compose gives it.

    A blank or missing setting gets hopper's default, and a relative folder is
    placed beside the input folder (same parent, so the same share). Folders
    come back as absolute paths when the input is known.

    This is the one function that knows hopper's defaults.
    """
    filled = {key: value for key, value in settings.items() if value is not None and value.strip()}
    name = filled.get(NAME, "")
    filled.setdefault(OUTPUT, "processed")
    filled.setdefault(UNPROCESSED, "_unprocessed")
    filled.setdefault(WORKSPACE, f"{WORKSPACE_FOLDER}/{name}")
    filled.setdefault(PROCESS, ".")
    if INPUT in filled:
        beside = PurePosixPath(filled[INPUT]).parent
        for key in (OUTPUT, UNPROCESSED, WORKSPACE):
            if not is_absolute(filled[key]):
                filled[key] = str(beside / filled[key])
    return filled


def is_absolute(path: str) -> bool:
    """An absolute path, counting one that starts with a compose variable
    (${MOVIES}/sorted): compose fills it in before hopper sees it."""
    return path.startswith("/") or path.startswith("$")


def split_steps(text: str) -> list[list[str]]:
    """HOPPER_POSTPROCESS as hopper reads it: shell command lines, separated by
    ; or new lines, each split into words the way a shell would.

    'cleanup "*.nfo"; notify'  ->  [["cleanup", "*.nfo"], ["notify"]]

    Raises ValueError for a line a shell couldn't read (an unclosed quote).
    """
    steps: list[list[str]] = []
    for line in text.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";")
        lexer.whitespace_split = True
        words: list[str] = []
        for token in lexer:
            if token and set(token) == {";"}:
                if words:
                    steps.append(words)
                words = []
            else:
                words.append(token)
        if words:
            steps.append(words)
    return steps


def split_process(text: str) -> list[str]:
    """HOPPER_PROCESS as hopper reads it: one command line (new lines are only
    spaces), split into words. The first word says what runs.

    Raises ValueError if it isn't one command a shell could read.
    """
    steps = split_steps(text.replace("\n", " "))
    if len(steps) != 1:
        raise ValueError(f"{PROCESS} is one command, not {len(steps)}")
    return steps[0]


def same_meaning(setting: str, old: str | None, new: str | None) -> bool:
    """Whether hopper would read two values of a setting the same way.

    Blank and unset are the same. The process and postprocess settings are
    compared word by word, so '"{ny} {vf}"' and "'{ny} {vf}'" are the same
    argument; everything else must match exactly.
    """
    old = old if old is not None and old.strip() else None
    new = new if new is not None and new.strip() else None
    if old is None or new is None:
        return old is new
    try:
        if setting == PROCESS:
            return split_process(old) == split_process(new)
        if setting == POSTPROCESS:
            return split_steps(old) == split_steps(new)
    except ValueError:
        pass                    # a value hopper can't read is only the same as itself
    return old == new


def module_kind(first_word: str) -> str:
    """What the first word of HOPPER_PROCESS asks for: "yours" (the module at
    /process, or from HOPPER_PROCESS_REPO), "built-in" (hopper's move, under
    any of its names, or none), or "unknown" (hopper refuses it)."""
    if first_word in YOUR_MODULE_WORDS or first_word.startswith("process."):
        return "yours"
    if first_word in BUILT_IN_WORDS:
        return "built-in"
    return "unknown"


def name_problem(name: str | None) -> str | None:
    """What's wrong with a hopper's name, or None if hopper accepts it."""
    if not name:
        return f"{NAME} is required: the hopper's name"
    if not NAME_RULE.match(name):
        return (f"{name!r} must be lower-case letters, digits, - or _, "
                "at most 32, starting with a letter or digit")
    if name in ("job", "dry") or name.endswith("-dry"):
        return f"{name!r} would make its job names ambiguous (job, dry and names ending in -dry)"
    return None


# -- move's rules ---------------------------------------------------------------------

@dataclass
class Rule:
    """One of move's rules: globs, then the destination they go to. No
    destination: placed as they arrived ({parent}/{name}). No globs: every file
    left, so only the last rule may have none."""
    globs: list[str]
    destination: str | None


def is_template(token: str) -> bool:
    """A token with a {field} in it is a destination; any other is a glob (move.py)."""
    return "{" in token or "}" in token


def move_rules(arguments: list[str]) -> list[Rule]:
    """move's arguments as its rules: globs collect until a destination closes a
    rule; globs left over at the end are a rule with no destination."""
    rules: list[Rule] = []
    globs: list[str] = []
    for token in arguments:
        if is_template(token):
            rules.append(Rule(globs, token))
            globs = []
        else:
            globs.append(token)
    if globs:
        rules.append(Rule(globs, None))
    return rules


def write_move(word: str, rules: list[Rule]) -> str:
    """HOPPER_PROCESS for move with these rules: the word, then a rule a line
    (hopper reads new lines as spaces), quoted only where hopper's split would
    need it; a glob that matches nothing is written ""."""
    lines = [word] + [" ".join([quote(glob) for glob in rule.globs]
                               + ([quote(rule.destination)] if rule.destination else []))
                      for rule in rules]
    return "\n".join(line for line in lines if line)


def quote(token: str) -> str:
    if token == "":
        return '""'
    if any(character in token for character in " \t\n'\"\\;#"):
        return shlex.quote(token)
    return token


def with_step(postprocess: str | None, step: str, mounts_postprocess: bool) -> str:
    """HOPPER_POSTPROCESS with one more step at the end, as hopper reads it.
    Unset means every script in /postprocess, so that's kept as * when the
    hopper mounts /postprocess; none (no steps) is replaced."""
    text = (postprocess or "").strip()
    if not text:
        return f"{ALL_STEPS}; {step}" if mounts_postprocess else step
    try:
        steps = split_steps(text)
    except ValueError:
        steps = None
    if steps and len(steps) == 1 and steps[0] in (["none"], ["null"]):
        return step
    if steps and len(steps) > 1:            # several: one a line, as the owner writes them
        return "\n".join([" ".join(quote(word) for word in words) + ";" for words in steps] + [step])
    return f"{text.rstrip(';').rstrip()}; {step}"
