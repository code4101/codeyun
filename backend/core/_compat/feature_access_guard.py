"""Compatibility alias; implementation and state belong to backend.core.access.feature_access_guard."""
import sys
from backend.core.access import feature_access_guard as _module

sys.modules[__name__] = _module
