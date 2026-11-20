"""Compatibility alias; implementation and state belong to backend.core.attendance.behavior_tree_service."""
import sys
from backend.core.attendance import behavior_tree_service as _module

sys.modules[__name__] = _module
