"""Compatibility alias; implementation and state belong to backend.core.video.keyframes."""
import sys
from backend.core.video import keyframes as _module

sys.modules[__name__] = _module
