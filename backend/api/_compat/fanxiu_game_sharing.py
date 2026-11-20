"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_game_sharing."""
import sys
from backend.api.routes.fanxiu import fanxiu_game_sharing as _module
sys.modules[__name__] = _module
