"""Compatibility alias; implementation and state belong to backend.core.fanxiu.behavior_tree.kernel_scheduler."""
import sys
from backend.core.fanxiu.behavior_tree import kernel_scheduler as _module

sys.modules[__name__] = _module
