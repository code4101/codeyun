"""Compatibility alias for backend.api.routes.development.github_projects."""
import sys
from backend.api.routes.development import github_projects as _module
sys.modules[__name__] = _module
