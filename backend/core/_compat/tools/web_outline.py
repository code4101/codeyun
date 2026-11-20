"""Compatibility alias for backend.core.web_content.outline."""
import sys
from backend.core.web_content import outline as _module
sys.modules[__name__] = _module
