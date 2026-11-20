"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.hot_update."""
import sys
from backend.core.fanxiu.catalog import hot_update as _module

sys.modules[__name__] = _module
