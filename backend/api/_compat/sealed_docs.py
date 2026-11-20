"""Compatibility alias for backend.api.routes.resources.sealed_docs."""
import sys
from backend.api.routes.resources import sealed_docs as _module
sys.modules[__name__] = _module
