"""Compatibility alias for backend.api.routes.runtime.hardware_temperature."""
import sys
from backend.api.routes.runtime import hardware_temperature as _module
sys.modules[__name__] = _module
