"""Compatibility alias; implementation and state belong to backend.core.runtime.public_frontend_deploy."""
import sys
from backend.core.runtime import public_frontend_deploy as _module

sys.modules[__name__] = _module
