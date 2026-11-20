"""Compatibility alias; implementation and state belong to backend.core.ai.chat."""
import sys
from backend.core.ai import chat as _module

sys.modules[__name__] = _module
