"""Compatibility alias; implementation and state belong to backend.core.notes.weekly_scheduler."""
import sys
from backend.core.notes import weekly_scheduler as _module

sys.modules[__name__] = _module
