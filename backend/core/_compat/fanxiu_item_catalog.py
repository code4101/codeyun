"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.item."""
import sys
from backend.core.fanxiu.catalog import item as _module

sys.modules[__name__] = _module
