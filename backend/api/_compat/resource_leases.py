"""Compatibility alias for backend.api.routes.runtime.resource_leases."""
import sys
from backend.api.routes.runtime import resource_leases as _module
sys.modules[__name__] = _module
