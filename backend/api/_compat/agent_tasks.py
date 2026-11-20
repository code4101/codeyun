"""Compatibility alias for backend.api.routes.agents.agent_tasks."""
import sys
from backend.api.routes.agents import agent_tasks as _module
sys.modules[__name__] = _module
