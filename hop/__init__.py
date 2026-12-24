"""hop: a stack of hoppers, read from one form and written as another.

A stack's compose file is read into Hoppers and the Folders between them
(``translate``, ``model``), checked (``checks``), changed (``edits``) and written
back in place. ``hop.language`` is the .hop language: its compiler, and its printer.

What a hopper is comes from hopper itself (``hopper.spec``): the submodule
external/hopper, installed beside this. Run from a clone without installing it, it's
found there.
"""
import importlib.util
import sys
from pathlib import Path

__version__ = "0.3.0"

if importlib.util.find_spec("hopper") is None:      # a clone, not installed: the submodule
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "external" / "hopper"))
