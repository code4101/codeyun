"""Compatibility alias; implementation and state belong to backend.core.ai.rime_context_prediction."""
import sys
from backend.core.ai import rime_context_prediction as _module

sys.modules[__name__] = _module
