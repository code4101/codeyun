"""Compatibility alias for backend.api.routes.ai.ai_privacy."""
import sys
from backend.api.routes.ai import ai_privacy as _module
sys.modules[__name__] = _module
