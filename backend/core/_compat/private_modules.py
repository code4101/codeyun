"""Compatibility alias; implementation and state belong to backend.plugins.private_registry."""
import sys
from backend.plugins import private_registry as _module

sys.modules[__name__] = _module
