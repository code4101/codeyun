"""Compatibility alias; implementation and state belong to backend.core.video.imports."""
import sys
from backend.core.video import imports as _module

sys.modules[__name__] = _module
