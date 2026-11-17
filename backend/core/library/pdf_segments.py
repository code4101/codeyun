"""Content-addressed PDF reading segments, independent of chapters and the archive.

The original remains the import/export authority. Reading assets are generated
only for the requested block, retain the original page graphics/text/rotation,
and can be regenerated after cache eviction. No whole-book split on first open.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

from filelock import FileLock
import pymupdf


@dataclass(frozen=True)
class PdfSegmentPolicy:
    threshold_bytes: int = 32 * 1024 * 1024
    # On the public tunnel, multi-megabyte PDFs cause several sequential range
    # round trips before a page can render. Favor a small directly readable unit.
    target_bytes: int = 256 * 1024
    max_bytes: int = 512 * 1024
    max_pages: int = 32

    def page_span(self, size_bytes: int, page_count: int) -> int:
        """Estimate a block using book density; actual output is checked below."""
        return max(1, min(self.max_pages, math.floor(self.target_bytes * page_count / max(1, size_bytes))))


class PdfSegmentStore:
    """Atomic, process-safe lazy storage with a 2 GiB/30-day LRU retention limit.

    A block is initially sized from average source bytes/page. Oversized output
    is bisected until it fits; an intrinsically oversized single page is retained
    losslessly and explicitly marked rather than silently reducing its quality.
    """
    VERSION = 1

    def __init__(self, root: Path, *, policy: PdfSegmentPolicy | None = None,
                 max_cache_bytes: int = 2 * 1024**3, max_age_seconds: int = 30 * 86400):
        self.root = root
        self.policy = policy or PdfSegmentPolicy()
        self.max_cache_bytes = max_cache_bytes
        self.max_age_seconds = max_age_seconds

    def prepare(self, source: Path, revision: str, page_count: int, page: int) -> list[dict]:
        """Return all independently readable segments covering this page's block.

        Page numbers are always global, one-based book locations. Locks and
        publication belong here; API callers must not stitch extraction steps.
        """
        if not 1 <= page <= page_count:
            raise ValueError("页码超出 PDF 页数")
        span = self.policy.page_span(source.stat().st_size, page_count)
        first = (page - 1) // span * span + 1
        last = min(page_count, first + span - 1)
        key = hashlib.sha256(f"{self.VERSION}:{revision}:{span}:{first}:{self.policy.max_bytes}".encode()).hexdigest()
        self.root.mkdir(parents=True, exist_ok=True)
        plan = self.root / f"{key}.json"
        # A fixed stripe count avoids leaving one lock file per evicted asset.
        with FileLock(str(self.root / f".stripe-{int(key[:4], 16) % 32}.lock"), timeout=60):
            parts = self._read_plan(plan, key, first, last)
            if parts is None:
                parts = []
                with pymupdf.open(source) as pdf:
                    if len(pdf) != page_count:
                        raise ValueError("PDF 页数已变化，请重新打开图书")
                    self._split(pdf, first, last, key, parts)
                self._publish(plan, json.dumps(parts).encode())
                self._prune({plan.name, *(part["filename"] for part in parts)})
            else:
                now = time.time()
                # Asset timestamps participate in HTTP ETag/If-Range. Updating
                # them on access turns later byte ranges into whole-file 200s.
                # Recency belongs to the plan, never to the immutable PDFs.
                os.utime(plan, (now, now))
            return [{**part, "path": self.root / part["filename"]} for part in parts]

    def _read_plan(self, plan, key, first, last):
        try:
            parts = json.loads(plan.read_text(encoding="utf-8"))
            cursor = first
            for part in parts:
                start, end = part["start"], part["end"]
                if start != cursor or not start <= end <= last:
                    return None
                name = f"{key}-{start}-{end}.pdf"
                path = self.root / name
                if part["filename"] != name or path.is_symlink() or path.stat().st_size != part["size_bytes"]:
                    return None
                cursor = end + 1
            return parts if cursor == last + 1 else None
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _split(self, source, first, last, key, parts):
        with pymupdf.open() as output:
            output.insert_pdf(source, from_page=first - 1, to_page=last - 1)
            data = output.tobytes(garbage=4, deflate=True, no_new_id=True)
        if len(data) > self.policy.max_bytes and first < last:
            del data
            middle = (first + last) // 2
            self._split(source, first, middle, key, parts)
            self._split(source, middle + 1, last, key, parts)
            return
        with pymupdf.open(stream=data, filetype="pdf") as check:
            if len(check) != last - first + 1:
                raise ValueError("PDF 阅读分片页数校验失败")
        name = f"{key}-{first}-{last}.pdf"
        self._publish(self.root / name, data)
        parts.append({"start": first, "end": last, "filename": name,
                      "size_bytes": len(data), "oversized_page": len(data) > self.policy.max_bytes})

    @staticmethod
    def _publish(target: Path, content: bytes):
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_bytes(content)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    def _prune(self, protected: set[str]):
        with FileLock(str(self.root / ".retention.lock"), timeout=30):
            now = time.time()
            files = []
            for path in self.root.iterdir():
                if path.is_symlink() or not re.fullmatch(r"[0-9a-f]{64}(?:-\d+-\d+)?\.(?:pdf|json)", path.name):
                    continue
                try:
                    stat = path.stat()
                    plan = self.root / f"{path.name[:64]}.json"
                    recency = plan.stat().st_mtime if plan.exists() else stat.st_mtime
                    files.append((recency, stat.st_size, path))
                except FileNotFoundError:
                    continue
            total = sum(size for _, size, _ in files)
            for modified, size, path in sorted(files):
                if path.name in protected:
                    continue
                if total <= self.max_cache_bytes and now - modified <= self.max_age_seconds:
                    continue
                try:
                    path.unlink()
                    total -= size
                except OSError:
                    pass  # Windows protects files already being streamed; retry next publication.
