"""Compatibility alias for backend.api.routes.runtime.local_jobs."""
import sys
from backend.api.routes.runtime import local_jobs as _module
sys.modules[__name__] = _module
