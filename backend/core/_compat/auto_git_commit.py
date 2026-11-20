"""Compatibility alias; implementation and state belong to backend.core.ai.auto_git_commit."""
import sys
from backend.core.ai import auto_git_commit as _module

sys.modules[__name__] = _module
