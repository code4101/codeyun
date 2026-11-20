"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.timeline."""
import sys
from backend.core.fanxiu.catalog import timeline as _module

sys.modules[__name__] = _module
