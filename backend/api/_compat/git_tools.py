"""Compatibility alias for backend.api.routes.ai.git_tools."""
import sys
from backend.api.routes.ai import git_tools as _module
sys.modules[__name__] = _module
