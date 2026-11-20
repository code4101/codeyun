"""Compatibility alias; implementation and state belong to backend.core.video.timing."""
import sys
from backend.core.video import timing as _module

sys.modules[__name__] = _module
