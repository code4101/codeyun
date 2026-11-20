"""Compatibility alias; implementation and state belong to backend.core.fanxiu.game.window_actions."""
import sys
from backend.core.fanxiu.game import window_actions as _module

sys.modules[__name__] = _module
