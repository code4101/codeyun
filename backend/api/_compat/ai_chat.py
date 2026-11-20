"""Compatibility alias for backend.api.routes.ai.ai_chat."""
import sys
from backend.api.routes.ai import ai_chat as _module
sys.modules[__name__] = _module
