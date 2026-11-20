"""Compatibility alias; implementation and state belong to backend.core.runtime.system_metrics."""
import sys
from backend.core.runtime import system_metrics as _module

sys.modules[__name__] = _module
