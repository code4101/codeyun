"""Compatibility alias; implementation and state belong to backend.core.ai.quota_refresh."""
import sys
from backend.core.ai import quota_refresh as _module

sys.modules[__name__] = _module
