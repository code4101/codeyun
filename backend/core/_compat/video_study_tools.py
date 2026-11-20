"""Compatibility alias; implementation and state belong to backend.core.video.tools."""
import sys
from backend.core.video import tools as _module

sys.modules[__name__] = _module
