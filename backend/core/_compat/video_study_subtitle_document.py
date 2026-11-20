"""Compatibility alias; implementation and state belong to backend.core.video.subtitle_document."""
import sys
from backend.core.video import subtitle_document as _module

sys.modules[__name__] = _module
