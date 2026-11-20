"""Compatibility alias; implementation and state belong to backend.core.fanxiu.game.ocr_utils."""
import sys
from backend.core.fanxiu.game import ocr_utils as _module

sys.modules[__name__] = _module
