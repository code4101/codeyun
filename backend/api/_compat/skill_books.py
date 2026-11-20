"""Compatibility alias for backend.api.routes.library.skill_books."""
import sys
from backend.api.routes.library import skill_books as _module
sys.modules[__name__] = _module
