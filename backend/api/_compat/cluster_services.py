"""Compatibility alias for backend.api.routes.runtime.cluster_services."""
import sys
from backend.api.routes.runtime import cluster_services as _module
sys.modules[__name__] = _module
