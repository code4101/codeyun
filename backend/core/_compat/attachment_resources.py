"""Compatibility alias; implementation and state belong to backend.core.resources.attachments."""
import sys
from backend.core.resources import attachments as _module

sys.modules[__name__] = _module
