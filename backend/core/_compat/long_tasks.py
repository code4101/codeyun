"""Compatibility alias; implementation and state belong to backend.core.runtime.long_tasks."""
import sys
from backend.core.runtime import long_tasks as _module

sys.modules[__name__] = _module
