"""Compatibility alias for backend.api.routes.admin.admin."""
import sys
from backend.api.routes.admin import admin as _module
sys.modules[__name__] = _module
