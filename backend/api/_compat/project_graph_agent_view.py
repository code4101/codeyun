"""Compatibility alias for backend.api.routes.project_graph.project_graph_agent_view."""
import sys
from backend.api.routes.project_graph import project_graph_agent_view as _module
sys.modules[__name__] = _module
