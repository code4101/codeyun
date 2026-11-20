"""Compatibility alias for backend.api.routes.runtime.task_manager."""
import sys
from backend.api.routes.runtime import task_manager as _module
sys.modules[__name__] = _module
