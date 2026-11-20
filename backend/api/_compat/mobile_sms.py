"""Compatibility alias for backend.api.routes.messaging.mobile_sms."""
import sys
from backend.api.routes.messaging import mobile_sms as _module
sys.modules[__name__] = _module
