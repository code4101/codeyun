"""Compatibility alias for backend.api.routes.devices.vision_bridge."""
import sys
from backend.api.routes.devices import vision_bridge as _module
sys.modules[__name__] = _module
