"""Compatibility alias for backend.api.routes.finance.freebill."""
import sys
from backend.api.routes.finance import freebill as _module
sys.modules[__name__] = _module
