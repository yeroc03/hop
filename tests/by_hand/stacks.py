"""Try hop on real stacks: every compose file in a folder, and in the folders inside it. Nothing is changed.

    uv run --no-project --python 3.13 --with . --with ./external/hopper python tests/by_hand/stacks.py ~/stacks

Each stack goes round every way there is, in memory, and should come out as it went in. No env file is
read: a variable without a default gets a made-up value, so nothing said here has a secret in it.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Iterator

sys.path[:0] = [str(Path(__file__).resolve().parents[2])]

from hop import formats, mounts, yaml                               # noqa: E402  (it's on the path only now)
from hop.compose import ComposeError                                # noqa: E402
from hop.env import Env                                             # noqa: E402
from hop.language import HopError                                   # noqa: E402
from hop.stack import Stack                                         # noqa: E402
from hopper.spec import design                                      # noqa: E402
from hopper.spec.contract import NAME, ContractError                # noqa: E402

MANY = 7919                                     # a max_files nobody has


def main(folders: list[str]) -> int:
    if not folders:
        print(__doc__)
        return 2
    files = [path for folder in folders for path in sorted(Path(folder).expanduser().rglob("*")) if path.suffix in (".yaml", ".yml") and path.is_file()]
    stacks = [(path, path.read_text()) for path in files if NAME in path.read_text(errors="replace")]
    wrong = 0
    for path, text in stacks:
        found = list(tried(text))
        wrong += bool(found)
        print(f"{'NOT OK' if found else 'ok':7} {path}")
        for one in found:
            print(f"        {one}")
    print(f"{len(stacks)} stacks, {wrong} with something wrong" if stacks else "there's no compose file with a hopper in there")
    return 1 if wrong or not stacks else 0


def tried(text: str) -> Iterator[str]:
    """What goes wrong with one of them."""
    try:
        found = yaml.read(text)
    except ComposeError as error:
        yield f"it can't be read: {error}"
        return
    if yaml.write(found.design, onto=text) != text:
        yield "written back untouched, it isn't the same file"
    refused = [mistake.message for mistake in found.said if mistake.level == "error"]
    if refused:                                 # it can be deployed, and edited: only hop's other forms can't have it
        yield from (f"a .stack can't say it: {message}" for message in refused)
        return
    for name in Stack(found.design).hoppers:
        yield from one_thing_changed(text, found.design, name)
    yield from round_the_other_forms(text, found.design)


def one_thing_changed(text: str, stack: design.Design, name: str) -> Iterator[str]:
    items = [copy.deepcopy(item) for item in stack.hoppers]
    for item in items:
        if item["name"] == name:
            item.setdefault("preprocess", {})["max_files"] = MANY
    lines, now = text.splitlines(), yaml.write(replace(stack, hoppers=tuple(items)), onto=text).splitlines()
    new = [line for line in now if line not in lines]
    if len(new) != 1 or "HOPPER_MAX_FILES" not in new[0] or len(now) - len(lines) not in (0, 1):
        yield f"HOPPER_MAX_FILES set for {name}, more than that changed: {len(new)} lines"


def round_the_other_forms(text: str, stack: design.Design) -> Iterator[str]:
    values = {name: made_up(name, stack) for name, default in stack.variables.items() if default is None}
    read = formats.Read(Stack(stack, Env(instead=values)), formats.COMPOSE, text)
    for form in (formats.STACK, formats.HOP, formats.JSON):
        try:
            other = formats.write(read, form)[0]
            back = replace(formats.read(other, f"x.{form}"), form=form)
            back.stack = replace(back.stack, env=read.stack.env)
            if formats.write(back, formats.COMPOSE, text)[0] != text:
                yield f"made a .{form} and written back, it isn't the same file"
            new = yaml.read(formats.write(back, formats.COMPOSE)[0]).design
            if form == formats.STACK and does(new, values) != does(stack, values):
                yield f"made a .{form} and that a new file, a hopper does something else"
        except (HopError, ContractError, ComposeError, formats.FormatError) as error:
            said = error.errors[0].message if isinstance(error, HopError) else str(error)
            yield f"made a .{form}, and that couldn't be read back: {said}"


def made_up(name: str, stack: design.Design) -> str:
    """A value for a variable: an address where one is needed, else a folder."""
    return ("https://made.up/" if re.search(rf'"kind": "git", "location": "\${{{name}}}', json.dumps(stack.hoppers)) else "/volume9/") + name.lower()


def does(stack: design.Design, values: dict[str, str]) -> dict[str, str]:
    """What each hopper does, whatever words that's written in."""
    found = {}
    for hopper in design.resolve(stack, values).hoppers:
        said = {**vars(hopper), **mounts.places(vars(hopper), {}), "docker": None}
        found[hopper.name] = json.dumps(said, default=vars, sort_keys=True)
    return found


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
