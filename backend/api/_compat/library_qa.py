"""Compatibility alias for backend.api.routes.library.library_qa."""
import sys
from backend.api.routes.library import library_qa as _module
sys.modules[__name__] = _module
