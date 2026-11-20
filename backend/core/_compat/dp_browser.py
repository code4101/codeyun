"""Compatibility alias; implementation and state belong to backend.core.devices.dp_browser."""
import sys
from backend.core.devices import dp_browser as _module

sys.modules[__name__] = _module
