"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_activities."""
import sys
from backend.api.routes.fanxiu import fanxiu_activities as _module
sys.modules[__name__] = _module
