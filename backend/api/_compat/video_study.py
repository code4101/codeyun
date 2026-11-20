"""Compatibility alias for backend.api.routes.video.video_study."""
import sys
from backend.api.routes.video import video_study as _module
sys.modules[__name__] = _module
