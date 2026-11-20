"""Compatibility alias for backend.api.routes.devices.device_control."""
import sys
from backend.api.routes.devices import device_control as _module
sys.modules[__name__] = _module
