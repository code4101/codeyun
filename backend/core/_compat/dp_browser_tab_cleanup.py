"""Compatibility alias; implementation and state belong to backend.core.devices.dp_browser_tab_cleanup."""
import sys
from backend.core.devices import dp_browser_tab_cleanup as _module

sys.modules[__name__] = _module
