"""Compatibility alias; implementation and state belong to backend.core.ai.git_commit."""
import sys
from backend.core.ai import git_commit as _module

sys.modules[__name__] = _module
