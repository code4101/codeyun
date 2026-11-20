"""Compatibility alias; implementation and state belong to backend.core.ai.providers.balances."""
import sys
from backend.core.ai.providers import balances as _module

if __name__ == "__main__":
    _module.main()
else:
    sys.modules[__name__] = _module
