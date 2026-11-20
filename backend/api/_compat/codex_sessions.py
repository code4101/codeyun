"""Compatibility alias for backend.api.routes.codex.codex_sessions."""
import sys
from backend.api.routes.codex import codex_sessions as _module
sys.modules[__name__] = _module
