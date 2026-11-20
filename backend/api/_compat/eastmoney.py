"""Compatibility alias for backend.api.routes.stock.eastmoney."""
import sys
from backend.api.routes.stock import eastmoney as _module
sys.modules[__name__] = _module
