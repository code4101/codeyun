"""Compatibility alias for backend.api.routes.devices.device."""
import sys
from backend.api.routes.devices import device as _module
sys.modules[__name__] = _module
