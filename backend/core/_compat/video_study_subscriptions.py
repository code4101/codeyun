"""Compatibility alias; implementation and state belong to backend.core.video.subscriptions."""
import sys
from backend.core.video import subscriptions as _module

sys.modules[__name__] = _module
