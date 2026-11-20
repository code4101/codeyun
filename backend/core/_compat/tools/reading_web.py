"""Compatibility alias for backend.core.web_content.reading."""
import sys
from backend.core.web_content import reading as _module
sys.modules[__name__] = _module
