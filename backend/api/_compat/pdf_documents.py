"""Compatibility alias for backend.api.routes.library.pdf_documents."""
import sys
from backend.api.routes.library import pdf_documents as _module
sys.modules[__name__] = _module
