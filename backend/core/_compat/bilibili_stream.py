"""Compatibility alias; implementation and state belong to backend.core.video.bilibili_stream."""
import sys
from backend.core.video import bilibili_stream as _module

sys.modules[__name__] = _module
