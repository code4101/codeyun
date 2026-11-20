"""Compatibility alias; implementation and state belong to backend.core.runtime.game_window_service."""
import sys
from backend.core.runtime import game_window_service as _module

sys.modules[__name__] = _module
