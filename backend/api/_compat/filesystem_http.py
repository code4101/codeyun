"""Compatibility alias for backend.api.protocols.filesystem."""
import sys
from backend.api.protocols import filesystem as _module
sys.modules[__name__] = _module
