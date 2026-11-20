"""Compatibility alias for backend.api.routes.library.reader_workspace."""
import sys
from backend.api.routes.library import reader_workspace as _module
sys.modules[__name__] = _module
