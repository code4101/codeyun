"""Compatibility alias; implementation and state belong to backend.core.ai.system_resources."""
import sys
from backend.core.ai import system_resources as _module

sys.modules[__name__] = _module
