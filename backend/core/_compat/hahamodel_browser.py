"""Compatibility alias; implementation and state belong to backend.core.ai.providers.hahamodel_browser."""
import sys
from backend.core.ai.providers import hahamodel_browser as _module

if __name__ == "__main__":
    _module.main()
else:
    sys.modules[__name__] = _module
