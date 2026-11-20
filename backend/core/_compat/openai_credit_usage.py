"""Compatibility alias; implementation and state belong to backend.core.ai.providers.openai_credit_usage."""
import sys
from backend.core.ai.providers import openai_credit_usage as _module

sys.modules[__name__] = _module
