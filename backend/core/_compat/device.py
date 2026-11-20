"""Compatibility alias; implementation and state belong to backend.core.devices.device."""
import sys
from backend.core.devices import device as _module

sys.modules[__name__] = _module
