"""Compatibility alias; implementation and state belong to backend.core.resources.backup_cleanup."""
import sys
from backend.core.resources import backup_cleanup as _module

sys.modules[__name__] = _module
