"""Compatibility alias for backend.api.routes.notes.note_docs."""
import sys
from backend.api.routes.notes import note_docs as _module
sys.modules[__name__] = _module
