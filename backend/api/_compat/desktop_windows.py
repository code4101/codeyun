"""Compatibility alias for backend.api.routes.devices.desktop_windows."""
import sys
from backend.api.routes.devices import desktop_windows as _module
sys.modules[__name__] = _module
