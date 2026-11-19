"""Route-free file-content transport shared by local and device HTTP routes.

File bytes belong to the filesystem; this adapter only builds FileResponse.
Core consumers resolve paths directly and do not depend on an HTTP response.
"""
from __future__ import annotations

import mimetypes
import os
from typing import Optional

from fastapi import HTTPException
from fastapi.responses import FileResponse

from backend.core.resources.filesystem_paths import resolve_request_path


def build_file_response(root_key: Optional[str] = None, rel_path: str = "", *, absolute_path: str = "") -> FileResponse:
    """Serve one scoped file inline, preserving MIME, filename and path errors.

    The path provider enforces the original scope policy. Authorization belongs
    to the calling route; FileResponse owns streaming and range handling. No file
    is read or response is created until this function is called.
    """
    target_path, _ = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    media_type, _ = mimetypes.guess_type(os.fspath(target_path))
    return FileResponse(
        path=os.fspath(target_path),
        media_type=media_type or "application/octet-stream",
        filename=target_path.name,
        content_disposition_type="inline",
    )

