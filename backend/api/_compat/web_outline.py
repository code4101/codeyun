"""Compatibility alias for backend.api.routes.web_content.web_outline."""
import sys
from backend.api.routes.web_content import web_outline as _module
sys.modules[__name__] = _module
