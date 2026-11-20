"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.audio."""
import sys
from backend.core.fanxiu.catalog import audio as _module

sys.modules[__name__] = _module
