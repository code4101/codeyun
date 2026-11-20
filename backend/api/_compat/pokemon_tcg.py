"""Compatibility alias for backend.api.routes.pokemon_tcg.pokemon_tcg."""
import sys
from backend.api.routes.pokemon_tcg import pokemon_tcg as _module
sys.modules[__name__] = _module
