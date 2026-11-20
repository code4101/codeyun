"""Compatibility alias; implementation and state belong to backend.core.fanxiu.catalog.apk_static."""
import sys
from backend.core.fanxiu.catalog import apk_static as _module

sys.modules[__name__] = _module
