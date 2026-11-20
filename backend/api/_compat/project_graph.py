"""Compatibility alias for backend.api.routes.project_graph.project_graph."""
import sys
from backend.api.routes.project_graph import project_graph as _module
sys.modules[__name__] = _module
