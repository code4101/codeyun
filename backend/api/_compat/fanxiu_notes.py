"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_notes."""
import sys
from backend.api.routes.fanxiu import fanxiu_notes as _module
sys.modules[__name__] = _module
