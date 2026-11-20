"""Compatibility alias for backend.api.routes.runtime.proxy_traffic_audit."""
import sys
from backend.api.routes.runtime import proxy_traffic_audit as _module
sys.modules[__name__] = _module
