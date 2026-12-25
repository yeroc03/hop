"""The hop command: a stack of hoppers, read from one form and written as another.

    hop movies.hop                      the stack, to the screen, as a .stack
    hop movies.hop movies.yaml          compile it: a compose file to deploy
    hop movies.yaml movies.hop          a compose file, as hop
    hop movies.stack movies.json        resolved, with the env file's values
    hop movies.yaml -t mermaid          a diagram, to the screen, for a page of Markdown
    hop movies.hop movies.yaml --force  into the compose file that's there: only what's different

What a file is, its name says: .stack, .hop, .yaml (compose), .json, .graph, .mmd (mermaid). A file of -
is standard input, and hop sees for itself what's in it.

It exits with 0 when all is well, 1 when the stack was written but has problems, and 2 when
nothing was written. What it has to say goes to standard error.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from hopper.spec.contract import ContractError

from . import __version__
from .compose import ComposeError
from .formats import COMPOSE, FORMATS, HOP, STACK, FormatError, format_of, read, write
from .language import HopError
from .templates import DEFAULT_SETUP, with_registry


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    out = Path(arguments.out) if arguments.out else None
    to = (format_of(out) if out else arguments.to) or (None if out else STACK)
    if out and arguments.to:
        return refuse(f"-t is for the screen: {out} says by its name what it is")
    if to is None:
        return refuse(f"{out}: can't tell the format from its name ({', '.join(ends[0] for ends in FORMATS.values())})")
    there = out is not None and out.exists()
    if there and not arguments.force:
        return refuse(f"{out} is there already: --force " + ("writes into it, only what's different" if to == COMPOSE else "writes over it"))
    env_file = Path(arguments.env_file) if arguments.env_file else None
    try:
        if env_file:
            env_file.read_bytes()                   # said now if it isn't there, not as names without a value
        text, folder = taken(arguments.input)
        if not text.strip():
            return refuse(f"{arguments.input}: there's nothing in it")
        name = "" if arguments.input == "-" else Path(arguments.input).name
        found = read(text, name, folder, env_file)
        onto = out.read_text() if there and to in (COMPOSE, HOP) else None
        written, notes = write(found, to, onto, setup_for(arguments), bool(arguments.web_ui or arguments.web_port), name)
    except HopError as error:
        for mistake in error.errors:
            print(mistake.said(arguments.input), file=sys.stderr)
        return 2
    except (ComposeError, ContractError, FormatError) as error:
        return refuse(f"{arguments.input}: {error}")
    except OSError as error:
        return refuse(f"{error.filename}: {error.strerror}")
    except UnicodeDecodeError:
        return refuse(f"{arguments.input}: it isn't text")
    for mistake in [*found.said, *notes]:
        print(mistake.said(arguments.input), file=sys.stderr)
    if out:
        try:
            out.write_text(written)
        except OSError as error:
            return refuse(f"{out}: {error.strerror}")
    else:
        sys.stdout.write(written)
    return 1 if found.has_problems else 0


def taken(name: str) -> tuple[str, Path | None]:
    """The input's text, and the folder its env files are in (None: it came down a pipe)."""
    if name == "-":
        return sys.stdin.read(), None
    path = Path(name)
    if not path.is_file() and path.exists():
        raise IsADirectoryError(21, "Is a folder", name)
    return path.read_text(), path.parent


def setup_for(arguments):
    """What a new compose file has that a stack doesn't say."""
    setup = replace(DEFAULT_SETUP, hoppers_folder=arguments.hoppers.rstrip("/") or "/", web_port=arguments.web_port or DEFAULT_SETUP.web_port)
    return with_registry(setup, arguments.registry)


def refuse(message: str) -> int:
    print(f"hop: {message}", file=sys.stderr)
    return 2


def parser() -> argparse.ArgumentParser:
    lines = (__doc__ or "").split("\n\n", 1)
    made = argparse.ArgumentParser(prog="hop", description=lines[0], epilog=lines[1],
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    made.add_argument("input", metavar="FROM", help="the stack: a .stack, a .hop, a compose file, a .json or a .graph (-: standard input)")
    made.add_argument("out", metavar="TO", nargs="?", help="the file to write (without one: to the screen)")
    made.add_argument("-t", "--to", choices=list(FORMATS), help="what to put on the screen (a .stack, unless this says)")
    made.add_argument("--force", action="store_true", help="write TO though it's there. In a compose file only what's different "
                                                           "changes, and its comments stay")
    made.add_argument("--env-file", metavar="FILE",
                      help="what gives the variables their values, instead of the env files beside FROM")
    made.add_argument("--version", action="version", version=f"hop {__version__}")
    new = made.add_argument_group("in a compose file, for what's new in it")
    new.add_argument("--web-ui", action="store_true", help="add the stack's web page, hopper-stack")
    new.add_argument("--web-port", metavar="N", type=int, help=f"the same, on this port ({DEFAULT_SETUP.web_port}; each stack needs its own)")
    new.add_argument("--hoppers", metavar="DIR", default=DEFAULT_SETUP.hoppers_folder,
                     help="where the hoppers keep their data: DIR/<stack>/<hopper>/data (default %(default)s)")
    new.add_argument("--registry", metavar="PREFIX", default="",
                     help="where the images come from: gitea.home.lan/hopper (default: built on this host)")
    return made
