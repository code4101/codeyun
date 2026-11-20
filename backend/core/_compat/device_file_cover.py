"""Compatibility alias; implementation and state belong to backend.core.devices.file_cover."""
import sys
from backend.core.devices import file_cover as _module

sys.modules[__name__] = _module
