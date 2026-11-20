"""Compatibility alias for backend.api.routes.project_graph.project_graph_agents."""
import sys
from backend.api.routes.project_graph import project_graph_agents as _module
sys.modules[__name__] = _module
