"""^, the preprocessor: how a hopper takes work in, and its parameters.

A hopper's preprocessor is everything hopper does before a processor runs:
noticing files, deciding which are ready and which make a job, and staging
them. hopper has one, ^base, so it's never swapped for another, only set:
each of its parameters is one of hopper's settings, called by the setting's
name in small letters, without its unit.

    --quiet 10m               HOPPER_QUIET_SECONDS=600     how long the input is still before a job
    --stalled 2h              HOPPER_STALLED_MINUTES=120   when an unfinished file stops holding it up
    --scan 10s                HOPPER_SCAN_SECONDS=10       how often the input is looked at
    --max-files 25            HOPPER_MAX_FILES=25          the most files in a job
    --staging copy            HOPPER_STAGING=copy          how a job gets its copies
    --first-scan all          HOPPER_FIRST_SCAN=all        what's there the first time: seen, or new
    --temp-patterns "*.part"  HOPPER_TEMP_PATTERNS=*.part  names of files still being written

A time is a whole number and its unit (90s, 10m, 2h): hopper counts some of
these in seconds and some in minutes, so a bare number would be a guess.
Whether hopper takes a value is hopper's to say (blueprint.setting_problem).

read turns the words in ^base(...) into settings; written turns settings
back into words, for the printer; in_order is the order they're put in a file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import blueprint
from .mistakes import error_at
from .tokens import Token

BASE = "base"                               # hopper's own, the only one: ^base, which every other is bound from
UNITS = {"h": 3600, "m": 60, "s": 1}        # longest first: 7200 is written 2h
TIME = re.compile(r"(?P<number>[0-9]+)(?P<unit>[smh])")


@dataclass(frozen=True)
class Parameter:
    name: str                       # as hop writes it: --quiet
    setting: str                    # hopper's: HOPPER_QUIET_SECONDS
    counted_in: str | None = None   # a time: the unit hopper's setting counts ("s", "m")


PARAMETERS = (
    Parameter("--quiet", "HOPPER_QUIET_SECONDS", "s"),
    Parameter("--stalled", "HOPPER_STALLED_MINUTES", "m"),
    Parameter("--scan", "HOPPER_SCAN_SECONDS", "s"),
    Parameter("--max-files", "HOPPER_MAX_FILES"),
    Parameter("--staging", "HOPPER_STAGING"),
    Parameter("--first-scan", "HOPPER_FIRST_SCAN"),
    Parameter("--temp-patterns", "HOPPER_TEMP_PATTERNS"),
)
BY_NAME = {parameter.name: parameter for parameter in PARAMETERS}


def read(words: list[Token]) -> dict[str, str]:
    """The settings these words give: --quiet 10m, or --quiet=10m."""
    settings: dict[str, str] = {}
    waiting = list(words)
    while waiting:
        word = waiting.pop(0)
        name, equals, text = word.text.partition("=")
        parameter = BY_NAME.get(name)
        if parameter is None:
            raise error_at(f"{word.raw} isn't one of ^base's parameters: they're {', '.join(BY_NAME)}", word)
        if parameter.setting in settings:
            raise error_at(f"{name} is given twice", word)
        given = word
        if not equals:
            if not waiting or waiting[0].text.startswith("--"):
                raise error_at(f"{name} is followed by its value", word)
            given = waiting.pop(0)
            text = given.text
        settings[parameter.setting] = value(parameter, text, given)
    return settings


def value(parameter: Parameter, text: str, token: Token) -> str:
    """One parameter's value as hopper's setting has it: 10m is 600 in seconds."""
    if parameter.counted_in:
        text = time(parameter, text, token)
    problem = blueprint.setting_problem(parameter.setting, text)
    if problem:
        raise error_at(problem.replace(parameter.setting, parameter.name), token)
    return text


def time(parameter: Parameter, text: str, token: Token) -> str:
    found = TIME.fullmatch(text)
    if found is None:
        raise error_at(f"{parameter.name} is a time, a whole number and its unit (90s, 10m, 2h), not {text}", token)
    seconds = int(found["number"]) * UNITS[found["unit"]]
    if seconds % UNITS[parameter.counted_in]:
        raise error_at(f"{parameter.name} is in whole minutes, not {text}", token)
    return str(seconds // UNITS[parameter.counted_in])


def in_order(settings: dict[str, str]) -> dict[str, str]:
    """The preprocessor's settings first, as they're listed here, then the rest:
    the same hopper is the same file, however its .hop says it."""
    first = {p.setting: settings[p.setting] for p in PARAMETERS if p.setting in settings}
    return {**first, **settings}


def written(settings: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """The words that give these settings, and the settings that are left: not
    the preprocessor's, or with a value hopper would refuse, which stays as it is."""
    words: list[str] = []
    left = dict(settings)
    for parameter in PARAMETERS:
        text = settings.get(parameter.setting)
        if text is None or blueprint.setting_problem(parameter.setting, text):
            continue
        if parameter.counted_in:
            if text != str(int(text)):                  # 0600, which 10m wouldn't give back
                continue
            text = as_time(int(text) * UNITS[parameter.counted_in])
        words += [parameter.name, text]
        del left[parameter.setting]
    return words, left


def as_time(seconds: int) -> str:
    """The longest unit that says it whole: 5400 is 90m."""
    unit, size = next((unit, size) for unit, size in UNITS.items() if seconds % size == 0)
    return f"{seconds // size}{unit}"
