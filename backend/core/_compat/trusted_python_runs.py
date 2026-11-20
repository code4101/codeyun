"""Compatibility alias; implementation and state belong to backend.core.devices.trusted_python_runs."""
import sys
from backend.core.devices import trusted_python_runs as _module

sys.modules[__name__] = _module
