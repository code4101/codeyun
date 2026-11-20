"""Compatibility alias; implementation and state belong to backend.core.runtime.management."""
import sys
from backend.core.runtime import management as _module

sys.modules[__name__] = _module
