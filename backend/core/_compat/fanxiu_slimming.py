"""Compatibility alias; implementation and state belong to backend.core.fanxiu.client.slimming."""
import sys
from backend.core.fanxiu.client import slimming as _module

sys.modules[__name__] = _module
