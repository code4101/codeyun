"""Compatibility alias for backend.core.runtime.websocket_connections."""
import sys
from backend.core.runtime import websocket_connections as _module
sys.modules[__name__] = _module
