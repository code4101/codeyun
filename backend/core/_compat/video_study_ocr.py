"""Compatibility alias; implementation and state belong to backend.core.video.ocr."""
import sys
from backend.core.video import ocr as _module

sys.modules[__name__] = _module
