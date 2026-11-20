"""Compatibility alias; implementation and state belong to backend.core.ai.providers.deepseek_balance."""
import sys
from backend.core.ai.providers import deepseek_balance as _module

sys.modules[__name__] = _module
