"""Compatibility alias; implementation and state belong to backend.core.resources.storage_usage."""
import sys
from backend.core.resources import storage_usage as _module

sys.modules[__name__] = _module
