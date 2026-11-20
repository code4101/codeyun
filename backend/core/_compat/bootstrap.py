"""Compatibility alias; implementation and state belong to backend.core.access.bootstrap."""
import sys
from backend.core.access import bootstrap as _module

sys.modules[__name__] = _module
