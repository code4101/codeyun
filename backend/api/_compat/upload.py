"""Compatibility alias for backend.api.routes.resources.upload."""
import sys
from backend.api.routes.resources import upload as _module
sys.modules[__name__] = _module
