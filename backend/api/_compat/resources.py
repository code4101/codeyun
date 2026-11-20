"""Compatibility alias for backend.api.routes.resources.resources."""
import sys
from backend.api.routes.resources import resources as _module
sys.modules[__name__] = _module
