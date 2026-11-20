"""Compatibility alias for backend.api.routes.library.linux_do_books."""
import sys
from backend.api.routes.library import linux_do_books as _module
sys.modules[__name__] = _module
