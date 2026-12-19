"""Render source media into browser-native thumbnail bytes, without HTTP responses.

Path policy, media classification and process launch retain their providers. No
cache is owned here: device cover persistence belongs to devices.file_cover and
its caller. Image codecs remain registered by the existing media provider.
HTTPException is retained for legacy error compatibility; adapters own response
headers, authorization, device routing and cover-cache decisions.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import HTTPException
from backend.core.resources.filesystem_paths import resolve_request_path
from backend.core.resources.filesystem_media import _resolve_media_kind
from backend.core.services.launcher import run_quiet


@dataclass(frozen=True)
class ThumbnailResult:
    """Encoded PNG/JPEG payload; no transport headers or persistent state."""
    content: bytes
    media_type: str


def generate_thumbnail(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    max_edge: int = 360,
    quality: int = 82,
) -> ThumbnailResult:
    """Render a scoped image/video synchronously using the existing media codecs.

    Images retain EXIF orientation, aspect ratio and alpha (PNG); opaque images
    and video frames return JPEG. Edge/quality limits and HTTPException details
    preserve the legacy contract. Video execution uses the shared quiet launcher
    with an eight-second timeout. This call neither caches nor persists covers;
    callers choose their own transport headers and cover-storage policy.
    """
    target_path, _ = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
    media_info = _resolve_media_kind(target_path)
    if not media_info:
        raise HTTPException(status_code=400, detail="Path is not a supported media file")

    clamped_edge = max(64, min(max_edge, 2048))
    clamped_quality = max(40, min(quality, 95))
    kind, _ = media_info
    if kind == "video":
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise HTTPException(status_code=501, detail="Video thumbnail generation requires ffmpeg")

        try:
            result = run_quiet(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    "0.2",
                    "-i",
                    os.fspath(target_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale=w={clamped_edge}:h={clamped_edge}:force_original_aspect_ratio=decrease",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "pipe:1",
                ],
                capture_output=True,
                check=True,
                timeout=8,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="Timed out generating video thumbnail") from exc
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.decode("utf-8", errors="ignore").strip() or "Failed to generate video thumbnail"
            raise HTTPException(status_code=500, detail=detail) from exc

        return ThumbnailResult(
            content=result.stdout,
            media_type="image/jpeg",
        )

    resampling = getattr(Image, "Resampling", Image).LANCZOS

    try:
        with Image.open(target_path) as source_image:
            preview_image = ImageOps.exif_transpose(source_image)
            has_alpha = (
                preview_image.mode in {"RGBA", "LA"}
                or (preview_image.mode == "P" and "transparency" in preview_image.info)
            )
            # Convert palette/alpha modes before resampling: resizing a "P"
            # image interpolates palette indexes and produces wrong colors.
            preview_image = preview_image.convert("RGBA" if has_alpha else "RGB")
            preview_image.thumbnail((clamped_edge, clamped_edge), resampling)

            buffer = io.BytesIO()

            if has_alpha:
                preview_image.save(buffer, format="PNG", optimize=True)
                media_type = "image/png"
            else:
                preview_image.save(
                    buffer,
                    format="JPEG",
                    quality=clamped_quality,
                    optimize=True,
                    progressive=True,
                )
                media_type = "image/jpeg"
    except UnidentifiedImageError as exc:
        raise HTTPException(status_code=400, detail="Failed to decode image") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return ThumbnailResult(
        content=buffer.getvalue(),
        media_type=media_type,
    )

