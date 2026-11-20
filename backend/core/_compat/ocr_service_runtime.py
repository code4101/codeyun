"""Compatibility alias; implementation and state belong to backend.core.runtime.ocr_service."""
import sys
from backend.core.runtime import ocr_service as _module

sys.modules[__name__] = _module
