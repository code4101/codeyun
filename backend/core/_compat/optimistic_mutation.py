"""Compatibility alias; implementation and state belong to backend.core.resources.optimistic_mutation."""
import sys
from backend.core.resources import optimistic_mutation as _module

sys.modules[__name__] = _module
