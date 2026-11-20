"""Compatibility alias; implementation and state belong to backend.core.fanxiu.player_profiles."""
import sys
from backend.core.fanxiu import player_profiles as _module

sys.modules[__name__] = _module
