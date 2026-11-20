"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_players."""
import sys
from backend.api.routes.fanxiu import fanxiu_players as _module
sys.modules[__name__] = _module
