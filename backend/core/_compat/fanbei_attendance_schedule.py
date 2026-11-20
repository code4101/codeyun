"""Compatibility alias; implementation and state belong to backend.core.attendance.fanbei_schedule."""
import sys
from backend.core.attendance import fanbei_schedule as _module

sys.modules[__name__] = _module
