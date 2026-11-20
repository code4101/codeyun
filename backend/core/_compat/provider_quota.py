"""Compatibility alias; implementation and state belong to backend.core.ai.providers.quota."""
import sys
from backend.core.ai.providers import quota as _module

sys.modules[__name__] = _module
