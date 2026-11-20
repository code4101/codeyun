"""Compatibility alias; implementation and state belong to backend.core.fanxiu.wechat_reminder."""
import sys
from backend.core.fanxiu import wechat_reminder as _module

sys.modules[__name__] = _module
