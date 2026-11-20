"""Compatibility alias; the shared implementation lives in core.plugins.extensions."""
import sys
from backend.core.plugins import extensions as _implementation

sys.modules[__name__] = _implementation
