"""The names hop goes by: hopper's, taken from its spec, and those around it (its images, the variables a stack's
containers read, the organizations its processors come from).

What a hopper is comes from hopper itself, ``hopper.spec`` (the submodule in external/hopper).
"""
from __future__ import annotations

import re

from hopper.spec import contract, move, settings
from hopper.spec import rules as hopper_rules

# The seven settings that give a hopper its shape. The others tune it.
SETTINGS = contract.SHAPE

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
Rule, move_rules, write_move = move.Rule, move.rules, move.write
is_template, chosen_branches, named_branches = move.is_template, move.chosen_branches, move.branches
DEFAULT_TEMPLATE = move.DEFAULT_TEMPLATE    # where move puts a file no destination names
parse_rules, RuleError = hopper_rules.parse, hopper_rules.RuleError       # the rules checked, as hopper reads them
CLASH_STEP = "clash"            # places a clash under another name, by rules like move's


def quote(token: str) -> str:
    """A word as hopper's settings split it, quoted only when it has to be."""
    return '""' if token == "" else contract.quote(token)
