"""Compatibility alias for backend.api.routes.codex.codex_setup."""
import sys
from backend.api.routes.codex import codex_setup as _module
sys.modules[__name__] = _module
