"""Compatibility alias; implementation and state belong to backend.core.runtime.proxy_traffic_audit_runtime."""
import sys
from backend.core.runtime import proxy_traffic_audit_runtime as _module

sys.modules[__name__] = _module
