"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_access."""
import sys
from backend.api.routes.fanxiu import fanxiu_access as _module
sys.modules[__name__] = _module
