"""Compatibility alias; implementation and state belong to backend.core.video.ocr_jobs."""
import sys
from backend.core.video import ocr_jobs as _module

sys.modules[__name__] = _module
