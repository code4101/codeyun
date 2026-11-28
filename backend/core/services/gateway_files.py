"""Metadata for the gateway's bounded file reader, using the original HTTP validators."""

from pathlib import Path
import stat

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse

from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot


def gateway_file_response(
    request: Request | None, path: Path, root: Path, media_type: str, *,
    content_type: str | None = None, cache_control: str | None = None,
) -> FileResponse | JSONResponse:
    headers = {"Cache-Control": cache_control} if cache_control is not None else None
    file = FileResponse(path, media_type=content_type, headers=headers)
    if request is None or not accepts_local_gateway_snapshot(request, media_type):
        return file
    try:
        resolved = path.resolve(strict=True)
        relative = resolved.relative_to(root.resolve(strict=True))
        info = resolved.stat()
    except (OSError, ValueError):
        return file
    if not stat.S_ISREG(info.st_mode):
        return file
    file.set_stat_headers(info)
    snapshot = {
        "path": relative.as_posix(),
        "size": info.st_size, "mtime_ns": str(info.st_mtime_ns),
        "content_type": file.headers["content-type"], "disposition": "",
        "modified": file.headers["last-modified"], "etag": file.headers["etag"],
    }
    if cache_control is not None:
        snapshot["cache_control"] = cache_control
    return JSONResponse(snapshot, media_type=media_type, headers={"Cache-Control": "private, no-store", "Vary": "Accept"})
