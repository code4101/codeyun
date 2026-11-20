"""Compatibility alias; implementation and state belong to backend.core.video.punctuation."""
import sys
from backend.core.video import punctuation as _module

sys.modules[__name__] = _module
