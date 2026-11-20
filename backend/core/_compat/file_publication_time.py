"""Compatibility alias; implementation and state belong to backend.core.resources.file_publication_time."""
import sys
from backend.core.resources import file_publication_time as _module

sys.modules[__name__] = _module
