"""Compatibility alias for backend.api.routes.notes.note_sheets."""
import sys
from backend.api.routes.notes import note_sheets as _module
sys.modules[__name__] = _module
