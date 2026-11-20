"""Compatibility alias for backend.api.routes.access.access."""
import sys
from backend.api.routes.access import access as _module
sys.modules[__name__] = _module
