"""Compatibility alias for backend.api.protocols.codex."""
import sys
from backend.api.protocols import codex as _module
sys.modules[__name__] = _module
