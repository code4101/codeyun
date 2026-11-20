"""Compatibility alias; implementation and state belong to backend.core.ai.git_reduction."""
import sys
from backend.core.ai import git_reduction as _module

sys.modules[__name__] = _module
