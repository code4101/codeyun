"""Compatibility alias for backend.api.routes.access.auth."""
import sys
from backend.api.routes.access import auth as _module
sys.modules[__name__] = _module
