"""Compatibility alias for backend.api.routes.messaging.wechat_archive."""
import sys
from backend.api.routes.messaging import wechat_archive as _module
sys.modules[__name__] = _module
