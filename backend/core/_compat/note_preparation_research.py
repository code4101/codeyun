"""Compatibility alias; implementation and state belong to backend.core.notes.preparation_research."""
import sys
from backend.core.notes import preparation_research as _module

sys.modules[__name__] = _module
