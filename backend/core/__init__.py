"""Domain application providers; assembly belongs to backend.standard/plugins.

Historical flat module imports are resolved lazily from _compat by Python's
normal package importer. Canonical domains are searched first. Compatibility
modules share the canonical module object, including caches, locks and patches.
New code imports the owning domain directly.
"""
from pathlib import Path as _Path

__path__.append(str(_Path(__file__).with_name("_compat")))
