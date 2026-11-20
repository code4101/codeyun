"""Compatibility alias; implementation and state belong to backend.core.reference_data.china_calendar."""
import sys
from backend.core.reference_data import china_calendar as _module

if __name__ == "__main__":
    _module.main()
else:
    sys.modules[__name__] = _module
