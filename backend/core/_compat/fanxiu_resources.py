"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.resources."""
import sys
from backend.core.fanxiu.catalog import resources as _module

sys.modules[__name__] = _module
