"""Compatibility alias for backend.api.routes.library.library_annotations."""
import sys
from backend.api.routes.library import library_annotations as _module
sys.modules[__name__] = _module
