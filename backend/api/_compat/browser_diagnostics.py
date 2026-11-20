"""Compatibility alias for backend.api.routes.runtime.browser_diagnostics."""
import sys
from backend.api.routes.runtime import browser_diagnostics as _module
sys.modules[__name__] = _module
