"""Compatibility alias for backend.api.routes.runtime.runtime_management."""
import sys
from backend.api.routes.runtime import runtime_management as _module
sys.modules[__name__] = _module
