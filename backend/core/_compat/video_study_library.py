"""Compatibility alias; implementation and state belong to backend.core.video.library."""
import sys
from backend.core.video import library as _module

sys.modules[__name__] = _module
