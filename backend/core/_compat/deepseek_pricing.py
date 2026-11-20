"""Compatibility alias; implementation and state belong to backend.core.ai.providers.deepseek_pricing."""
import sys
from backend.core.ai.providers import deepseek_pricing as _module

if __name__ == "__main__":
    _module.main()
else:
    sys.modules[__name__] = _module
