"""Compatibility alias for backend.api.routes.fanxiu.fanxiu."""
import sys
from backend.api.routes.fanxiu import fanxiu as _module
sys.modules[__name__] = _module
