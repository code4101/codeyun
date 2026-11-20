"""Compatibility alias for backend.api.routes.admin.admin_feature_access."""
import sys
from backend.api.routes.admin import admin_feature_access as _module
sys.modules[__name__] = _module
