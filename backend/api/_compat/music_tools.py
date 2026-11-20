"""Compatibility alias for backend.api.routes.music.music_tools."""
import sys
from backend.api.routes.music import music_tools as _module
sys.modules[__name__] = _module
