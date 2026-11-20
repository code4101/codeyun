"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.wiki."""
import sys
from backend.core.fanxiu.catalog import wiki as _module

sys.modules[__name__] = _module
