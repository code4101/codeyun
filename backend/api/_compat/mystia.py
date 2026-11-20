"""Compatibility alias for backend.api.routes.mystia.mystia."""
import sys
from backend.api.routes.mystia import mystia as _module
sys.modules[__name__] = _module
