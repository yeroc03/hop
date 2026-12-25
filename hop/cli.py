"""The hop command: a stack of hoppers, read from one form and written as another.

    hop movies.hop movies.yaml          compile it: a compose file to deploy
    hop movies.yaml movies.hop          a compose file, as hop
    hop movies.hop movies.stack         the stack itself, its variables by their names
    hop movies.stack movies.json        resolved, with the env file's values
    hop movies.hop                      as JSON, to the screen
    hop movies.yaml -t mermaid          as a diagram, for a page of Markdown
    hop movies.stack movies.graph       its hoppers and folders, and every line between them

The format is in the file's name: .hop, .yaml (compose), .stack, .json, .graph, .mmd (mermaid).
-f and -t say it when the name doesn't. With no file to write it goes to standard output, as JSON
unless -t says otherwise. A file of - is standard input.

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
from .exchange import ExchangeError
from .formats import FORMATS, JSON, READ, STACK, format_of, looks_like, read, write
from .language import HopError
from .language.mistakes import Mistake
from .templates import DEFAULT_SETUP, with_registry


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    if arguments.output and arguments.out:
        return refuse(f"it can go to {arguments.out} or to {arguments.output}, not both")
    out = Path(arguments.output or arguments.out) if arguments.output or arguments.out else None
    to = arguments.to or (format_of(out) if out else JSON)
    if to is None:
        return refuse(f"{out}: can't tell the format from its name: say it with -t")
    if out and out.exists() and not arguments.force:
        return refuse(f"{out} is there already: --force writes over it")
    env_file = Path(arguments.env_file) if arguments.env_file else None
    try:
        if env_file:
            env_file.read_bytes()                   # said now if it isn't there, not as names without a value
        text, folder = taken(arguments.input)
        if not text.strip():
            return refuse(f"{arguments.input}: there's nothing in it")
        name = "stack.hop" if arguments.input == "-" else Path(arguments.input).name
        found = read(text, arguments.format or format_of(arguments.input) or looks_like(text), name, folder,
                     env_file, setup_for(arguments), needs_values=to != STACK)
        written, notes = write(found, to)
    except HopError as error:
        for mistake in error.errors:
            print(mistake.said(arguments.input), file=sys.stderr)
        return 2
    except (ComposeError, ContractError, ExchangeError) as error:
        return refuse(f"{arguments.input}: {error}")
    except OSError as error:
        return refuse(f"{error.filename}: {error.strerror}")
    except UnicodeDecodeError:
        return refuse(f"{arguments.input}: it isn't text")
    for mistake in [*found.said, *(Mistake("note", note) for note in notes)]:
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
    """What a new compose file has that a .hop or JSON doesn't say."""
    setup = replace(DEFAULT_SETUP, hoppers_folder=arguments.hoppers.rstrip("/") or "/", web_port=arguments.web_port)
    return with_registry(setup, arguments.registry)


def refuse(message: str) -> int:
    print(f"hop: {message}", file=sys.stderr)
    return 2


def parser() -> argparse.ArgumentParser:
    lines = (__doc__ or "").split("\n\n", 1)
    made = argparse.ArgumentParser(prog="hop", description=lines[0], epilog=lines[1],
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    made.add_argument("input", metavar="FROM", help="the stack: a .hop, a compose file, a .stack or a .json "
                                                    "(-: standard input)")
    made.add_argument("out", metavar="TO", nargs="?", help="the file to write (without one: to the screen)")
    made.add_argument("-o", "--output", metavar="TO", help="the same")
    made.add_argument("-f", "--from", dest="format", choices=READ, help="the format FROM is in")
    made.add_argument("-t", "--to", choices=list(FORMATS), help="the format to write")
    made.add_argument("--force", action="store_true", help="write over TO if it's there")
    made.add_argument("--env-file", metavar="FILE",
                      help="what to fill ${NAMES} in from, instead of the env files beside FROM")
    made.add_argument("--version", action="version", version=f"hop {__version__}")
    new = made.add_argument_group("in a compose file made from a .hop or JSON")
    new.add_argument("--hoppers", metavar="DIR", default=DEFAULT_SETUP.hoppers_folder,
                     help="where the hoppers keep their data: DIR/<stack>/<hopper>/data (default %(default)s)")
    new.add_argument("--registry", metavar="PREFIX", default="",
                     help="where the images come from: gitea.home.lan/hopper (default: built on this host)")
    new.add_argument("--web-port", metavar="N", type=int, default=DEFAULT_SETUP.web_port,
                     help="the web UI's port (default %(default)s; each stack needs its own)")
    return made
