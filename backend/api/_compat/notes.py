"""Compatibility alias for backend.api.routes.notes.notes."""
import sys
from backend.api.routes.notes import notes as _module
sys.modules[__name__] = _module
