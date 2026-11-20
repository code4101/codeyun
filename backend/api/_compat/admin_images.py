"""Compatibility alias for backend.api.routes.admin.admin_images."""
import sys
from backend.api.routes.admin import admin_images as _module
sys.modules[__name__] = _module
