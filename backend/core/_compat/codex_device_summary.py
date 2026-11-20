"""Compatibility alias; implementation and state belong to backend.core.devices.codex_summary."""
import sys
from backend.core.devices import codex_summary as _module

sys.modules[__name__] = _module
