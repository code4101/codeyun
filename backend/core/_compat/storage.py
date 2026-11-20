"""Compatibility alias; implementation and state belong to backend.core.resources.storage."""
import sys
from backend.core.resources import storage as _module

sys.modules[__name__] = _module
