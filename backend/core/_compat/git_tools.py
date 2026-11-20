"""Compatibility alias; implementation and state belong to backend.core.ai.git_tools."""
import sys
from backend.core.ai import git_tools as _module

sys.modules[__name__] = _module
