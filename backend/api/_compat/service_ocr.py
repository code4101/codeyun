"""Compatibility alias for backend.api.routes.ocr.service_ocr."""
import sys
from backend.api.routes.ocr import service_ocr as _module
sys.modules[__name__] = _module
