"""Compatibility alias; implementation and state belong to backend.core.fanxiu.data_annotation.jobs."""
import sys
from backend.core.fanxiu.data_annotation import jobs as _module

sys.modules[__name__] = _module
