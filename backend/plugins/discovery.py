"""Compatibility alias; the shared implementation lives in core.plugins.discovery."""
import sys
from backend.core.plugins import discovery as _implementation

sys.modules[__name__] = _implementation
