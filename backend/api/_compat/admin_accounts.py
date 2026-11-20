"""Compatibility alias for backend.api.routes.admin.admin_accounts."""
import sys
from backend.api.routes.admin import admin_accounts as _module
sys.modules[__name__] = _module
