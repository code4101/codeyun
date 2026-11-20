"""Compatibility alias; implementation and state belong to backend.core.pokemon_tcg.translation."""
import sys
from backend.core.pokemon_tcg import translation as _module

sys.modules[__name__] = _module
