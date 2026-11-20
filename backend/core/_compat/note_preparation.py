"""Compatibility alias; implementation and state belong to backend.core.notes.preparation."""
import sys
from backend.core.notes import preparation as _module

sys.modules[__name__] = _module
