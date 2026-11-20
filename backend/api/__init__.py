"""HTTP adapters grouped under routes; protocol conversion under protocols.

Legacy flat imports resolve lazily from _compat and share canonical module
objects. New imports and reload_policy sources always name the real owner.
"""
from pathlib import Path as _Path
__path__.append(str(_Path(__file__).with_name("_compat")))
