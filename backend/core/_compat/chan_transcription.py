"""Compatibility alias; implementation and state belong to backend.core.video.chan_transcription."""
import sys
from backend.core.video import chan_transcription as _module

sys.modules[__name__] = _module
