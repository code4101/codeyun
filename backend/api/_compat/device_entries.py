"""Compatibility alias for backend.api.routes.devices.device_entries."""
import sys
from backend.api.routes.devices import device_entries as _module
sys.modules[__name__] = _module
