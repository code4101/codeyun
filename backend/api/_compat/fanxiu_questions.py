"""Compatibility alias for backend.api.routes.fanxiu.fanxiu_questions."""
import sys
from backend.api.routes.fanxiu import fanxiu_questions as _module
sys.modules[__name__] = _module
