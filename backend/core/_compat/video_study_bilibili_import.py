"""Compatibility alias; implementation and state belong to backend.core.video.bilibili_import."""
import sys
from backend.core.video import bilibili_import as _module

sys.modules[__name__] = _module
