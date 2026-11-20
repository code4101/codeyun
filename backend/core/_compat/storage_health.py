"""Compatibility alias; implementation and state belong to backend.core.resources.storage_health."""
import sys
from backend.core.resources import storage_health as _module

sys.modules[__name__] = _module
