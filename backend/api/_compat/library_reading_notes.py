"""Compatibility alias for backend.api.routes.library.library_reading_notes."""
import sys
from backend.api.routes.library import library_reading_notes as _module
sys.modules[__name__] = _module
