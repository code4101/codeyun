"""Compatibility alias; implementation and state belong to backend.core.video.study."""
import sys
from backend.core.video import study as _module

sys.modules[__name__] = _module
