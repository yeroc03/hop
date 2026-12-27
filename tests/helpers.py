"""What the test files share: where the test stacks are, and a few small tools.

The stacks in stacks/ are compose files as they sit on disk:
    nas/      the owner's media stack from the NAS: its five files as they are,
              and the five in one file (media.yaml), the shape hop works with
    hopper/   hopper's own compose.yaml (0.8.0's), with test.env for its variables
    made/     made by hand: a chain of three, a fan-out, a fan-in, a broken pipe,
              and YAML that trips up writers (awkward.yaml)
"""
import difflib
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent))           # the package, without installing it

from hop import formats                          # noqa: E402  (it's on the path only now)

STACKS = TESTS / "stacks"
HOP = STACKS / "hop"

# A small .hop to put lines after.
HEAD = """\
stack s
$root = /volume2/x
$in   = $root(_in)
$out  = $root(out)
"""


def examples() -> list[Path]:
    """The example .hop files."""
    return sorted(HOP.glob("*.hop"))


def compiled(text: str, folder: Path | None = HOP) -> formats.Read:
    """A .hop, read: its stack, and what's said of it."""
    return formats.read(text, "test.hop", folder)


def to_yaml(text: str, onto: str | None = None, **how) -> str:
    """A .hop as a compose file, or put into the one that's there. With no env files to look in, so any <NAME> will do."""
    return formats.write(compiled(text, None), formats.COMPOSE, onto, **how)[0]


def stack_files() -> list[Path]:
    """Every test stack."""
    return sorted(STACKS.rglob("*.yaml"))


def stack_text(name: str) -> str:
    """One test stack's text, by its path under stacks/ ("nas/media.yaml")."""
    return (STACKS / name).read_text()


def changed_lines(before: str, after: str) -> tuple[list[str], list[str]]:
    """The lines taken out of before, and the lines put into after."""
    removed, added = [], []
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0):
        if line.startswith("---") or line.startswith("+++"):
            continue
        if line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    return removed, added


def indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def compose_problem(text: str, folder: Path) -> str | None:
    """What docker compose says is wrong with a compose file's text, or None if it
    accepts it. Read as if it sat in folder (where its env files are). Skips the
    test when docker compose isn't installed."""
    if shutil.which("docker") is None or subprocess.run(
            ["docker", "compose", "version"], capture_output=True).returncode != 0:
        raise unittest.SkipTest("docker compose isn't installed")
    command = ["docker", "compose", "--project-directory", str(folder)]
    if (folder / "test.env").exists():
        command += ["--env-file", str(folder / "test.env")]
    result = subprocess.run(command + ["-f", "-", "config", "-q"], input=text,
                            capture_output=True, text=True)
    return None if result.returncode == 0 else result.stderr.strip()
