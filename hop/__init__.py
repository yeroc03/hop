"""hop: a stack of hoppers, read from one form and written as another.

Every form is read into a .stack (``hopper.spec.design``) and written from one: ``yaml`` for a compose file,
``language`` for a .hop, ``formats`` for all of them. ``stack`` is one in hand, with its env files; ``rules`` says what's
wrong with it, ``moves`` changes it as hopper-yard's board does, and ``merge`` takes a change made in one form to another.

What a hopper is comes from hopper itself (``hopper.spec``): the submodule
external/hopper, installed beside this. Run from a clone without installing it, it's
found there.
"""
import importlib.util
import sys
from pathlib import Path

__version__ = "0.5.0"

if importlib.util.find_spec("hopper") is None:      # a clone, not installed: the submodule
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "external" / "hopper"))
