"""Compatibility alias for backend.api.routes.messaging.wechat_bots."""
import sys
from backend.api.routes.messaging import wechat_bots as _module
sys.modules[__name__] = _module
