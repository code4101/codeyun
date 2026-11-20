"""Compatibility alias; implementation and state belong to backend.core.codex.sessions."""
import sys
from backend.core.codex import sessions as _module

sys.modules[__name__] = _module
