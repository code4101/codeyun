"""Compatibility alias for backend.api.routes.admin.admin_downloads."""
import sys
from backend.api.routes.admin import admin_downloads as _module
sys.modules[__name__] = _module
