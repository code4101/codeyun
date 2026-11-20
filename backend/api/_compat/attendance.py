"""Compatibility alias for backend.api.routes.attendance.attendance."""
import sys
from backend.api.routes.attendance import attendance as _module
sys.modules[__name__] = _module
