"""Compatibility alias; implementation and state belong to backend.core.xiaoe.text_archive."""
import sys
from backend.core.xiaoe import text_archive as _module

sys.modules[__name__] = _module
