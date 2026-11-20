"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_resources."""
import sys
from backend.api.routes.fanxiu import fanxiu_resources as _module
sys.modules[__name__] = _module
