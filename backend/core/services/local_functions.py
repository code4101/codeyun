"""Explicit pure-function generations; stable facades retain their Python contracts.

Only reviewed sources in reload_policy are eligible. Imports stay stable; this
does not recursively reload dependencies. A call snapshots one module and runs
outside the publication lock. Execution errors propagate without replaying the
call (callbacks may have read state); only load/contract failures retain old code.
"""
from __future__ import annotations
import hashlib
import inspect
import logging
from pathlib import Path
import sys
import threading
import types
import uuid
from .reload_policy import LOCAL_FUNCTION_SOURCES

logger = logging.getLogger(__name__)
_instances = {}


class LocalFunctions:
    def __init__(self, source: str, contracts: dict, *, root: Path | None = None):
        if source not in LOCAL_FUNCTION_SOURCES:
            raise ValueError(f"Unreviewed function source: {source}")
        self.source = source
        self.path = (root or Path(__file__).resolve().parents[3]) / source
        self.contracts = {name: inspect.signature(fn) for name, fn in contracts.items()}
        self.lock = threading.RLock()
        self.module = None
        self.signature = None
        self.active = self.attempted = None
        self.error = None
        if root is None:
            if source in _instances:
                raise ValueError(f"Duplicate function owner: {source}")
            _instances[source] = self

    def snapshot(self):
        with self.lock:
            try:
                stat = self.path.stat()
                signature = (stat.st_mtime_ns, stat.st_size)
                if signature == self.signature and self.module is not None:
                    return self.module
                data = self.path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                self.signature = signature
                if digest == self.attempted:
                    if digest == self.active:
                        self.error = None
                    if self.module is not None:
                        return self.module
                self.attempted = digest
                package = ".".join(Path(self.source).parts[:-1])
                name = f"{package}._functions_{uuid.uuid4().hex}"
                candidate = types.ModuleType(name)
                candidate.__file__, candidate.__package__ = str(self.path), package
                sys.modules[name] = candidate
                try:
                    exec(compile(data, str(self.path), "exec", dont_inherit=True), candidate.__dict__)
                    for export, signature in self.contracts.items():
                        fn = getattr(candidate, export, None)
                        if not inspect.isfunction(fn) or inspect.iscoroutinefunction(fn):
                            raise ValueError(f"Missing synchronous function: {export}")
                        if inspect.signature(fn) != signature:
                            raise ValueError(f"Function contract changed: {export}")
                    if self.path.read_bytes() != data:
                        self.signature = self.attempted = None
                        raise ValueError("Source changed during construction; retry next call")
                finally:
                    sys.modules.pop(name, None)
                self.module, self.active, self.error = candidate, digest, None
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                if self.module is None:
                    raise
                logger.warning("Function update rejected; retaining old generation: %s: %s", self.source, self.error)
            return self.module

    def call(self, name, *args, **kwargs):
        module = self.snapshot()
        return getattr(module, name)(*args, **kwargs)

    def describe(self):
        """Read-only status; never executes a pending candidate."""
        with self.lock:
            try:
                disk = hashlib.sha256(self.path.read_bytes()).hexdigest()
                error = self.error
            except OSError as exc:
                disk, error = None, type(exc).__name__
            state = ("missing" if disk is None else "active" if disk == self.active
                     else "rejected" if disk == self.attempted and error else "pending")
            return dict(source=self.source, state=state, active_revision=self.active,
                        attempted_revision=self.attempted, disk_revision=disk,
                        error=error, exports=list(self.contracts))


def local_function_status():
    return [instance.describe() for instance in tuple(_instances.values())]
