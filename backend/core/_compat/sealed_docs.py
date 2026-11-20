"""Compatibility alias; implementation and state belong to backend.core.resources.sealed_docs."""
import sys
from backend.core.resources import sealed_docs as _module

sys.modules[__name__] = _module
