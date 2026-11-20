"""Compatibility alias; implementation and state belong to backend.core.xiaoe.incremental_job."""
import sys
from backend.core.xiaoe import incremental_job as _module

sys.modules[__name__] = _module
