"""Compatibility alias; implementation and state belong to backend.core.benchmarks.frontierbench."""
import sys
from backend.core.benchmarks import frontierbench as _module

sys.modules[__name__] = _module
