"""Compatibility alias for backend.api.routes.notes.notes_preparation."""
import sys
from backend.api.routes.notes import notes_preparation as _module
sys.modules[__name__] = _module
