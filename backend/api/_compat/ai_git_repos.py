"""Compatibility alias for backend.api.routes.ai.ai_git_repos."""
import sys
from backend.api.routes.ai import ai_git_repos as _module
sys.modules[__name__] = _module
