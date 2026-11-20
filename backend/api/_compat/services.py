"""Compatibility alias for backend.api.routes.runtime.services."""
import sys
from backend.api.routes.runtime import services as _module
sys.modules[__name__] = _module
