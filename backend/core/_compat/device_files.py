"""Compatibility alias; implementation and state belong to backend.core.devices.files."""
import sys
from backend.core.devices import files as _module

sys.modules[__name__] = _module
