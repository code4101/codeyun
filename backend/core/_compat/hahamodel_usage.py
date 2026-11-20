"""Compatibility alias; implementation and state belong to backend.core.ai.providers.hahamodel_usage."""
import sys
from backend.core.ai.providers import hahamodel_usage as _module

sys.modules[__name__] = _module
