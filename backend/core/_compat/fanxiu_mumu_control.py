"""Compatibility alias; implementation and state belong to backend.core.fanxiu.client.mumu_control."""
import sys
from backend.core.fanxiu.client import mumu_control as _module

sys.modules[__name__] = _module
