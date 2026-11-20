"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_remote."""
import sys
from backend.api.routes.fanxiu import fanxiu_remote as _module
sys.modules[__name__] = _module
