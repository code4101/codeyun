"""Compatibility alias for backend.api.routes.resources.filesystem."""
import sys
from backend.api.routes.resources import filesystem as _module
sys.modules[__name__] = _module
