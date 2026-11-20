"""Compatibility alias; implementation and state belong to backend.core.xiaoe.audio_archive."""
import sys
from backend.core.xiaoe import audio_archive as _module

sys.modules[__name__] = _module
