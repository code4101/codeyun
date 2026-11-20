"""Compatibility alias for backend.api.routes.research.paper_research."""
import sys
from backend.api.routes.research import paper_research as _module
sys.modules[__name__] = _module
