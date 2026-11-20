"""Compatibility alias; implementation and state belong to backend.core.video.archive."""
import sys
from backend.core.video import archive as _module

sys.modules[__name__] = _module
