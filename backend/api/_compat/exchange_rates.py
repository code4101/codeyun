"""Compatibility alias for backend.api.routes.reference_data.exchange_rates."""
import sys
from backend.api.routes.reference_data import exchange_rates as _module
sys.modules[__name__] = _module
