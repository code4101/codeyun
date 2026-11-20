"""Compatibility alias for backend.api.routes.ai.rime_context_prediction."""
import sys
from backend.api.routes.ai import rime_context_prediction as _module
sys.modules[__name__] = _module
