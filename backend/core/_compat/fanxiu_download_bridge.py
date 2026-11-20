"""Compatibility alias; implementation and state belong to backend.core.fanxiu.client.download_bridge."""
import sys
from backend.core.fanxiu.client import download_bridge as _module

sys.modules[__name__] = _module
