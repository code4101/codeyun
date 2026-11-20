"""Compatibility alias; implementation and state belong to backend.core.xiaoe.media_layout."""
import sys
from backend.core.xiaoe import media_layout as _module

sys.modules[__name__] = _module
