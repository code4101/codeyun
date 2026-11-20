"""Compatibility alias; implementation and state belong to backend.core.notes.metadata_feedback."""
import sys
from backend.core.notes import metadata_feedback as _module

sys.modules[__name__] = _module
