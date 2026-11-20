"""Compatibility alias; implementation and state belong to backend.core.messaging.wechat_moments."""
import sys
from backend.core.messaging import wechat_moments as _module

sys.modules[__name__] = _module
