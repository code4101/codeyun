"""Compatibility alias; implementation and state belong to backend.core.fanxiu.data_annotation.debug_eval."""
import sys
from backend.core.fanxiu.data_annotation import debug_eval as _module

sys.modules[__name__] = _module
