"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_instrumentation."""
import sys
from backend.api.routes.fanxiu import fanxiu_instrumentation as _module
sys.modules[__name__] = _module
