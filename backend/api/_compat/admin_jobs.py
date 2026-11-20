"""Compatibility alias for backend.api.routes.admin.admin_jobs."""
import sys
from backend.api.routes.admin import admin_jobs as _module
sys.modules[__name__] = _module
