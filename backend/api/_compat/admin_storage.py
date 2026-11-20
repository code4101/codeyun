"""Compatibility alias for backend.api.routes.admin.admin_storage."""
import sys
from backend.api.routes.admin import admin_storage as _module
sys.modules[__name__] = _module
