"""Compatibility alias; implementation and state belong to backend.core.xiaoe.video_archive."""
import sys
from backend.core.xiaoe import video_archive as _module

sys.modules[__name__] = _module
