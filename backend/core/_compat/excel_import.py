"""Compatibility alias; implementation and state belong to backend.core.resources.excel_import."""
import sys
from backend.core.resources import excel_import as _module

sys.modules[__name__] = _module
