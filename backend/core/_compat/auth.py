"""Compatibility alias; implementation and state belong to backend.core.access.auth."""
import sys
from backend.core.access import auth as _module

sys.modules[__name__] = _module
