"""Pure scoring of annotated boxes against live WeChat frames.

Semantics follow the fanxiu matcher so annotations mean the same thing:
similarity is the percentage (0–100) of pixels whose largest channel
difference is within ``pixelTolerance``. A Shape is found at its annotated box,
optionally within a small search radius (layout jitter), or by scanning a
region (list items, message bubbles) where every hit is verified with the same
pixel rule. OCR runs on the unfiltered crop through the shared OCR service.

WeChat is a crisp desktop UI captured at a fixed size, so no scale search,
blur or tolerance images are needed; masks are optional single-channel 0/255.
WeChat 4.x draws the sidebar and title bar on a translucent (acrylic) backdrop
whose colour follows whatever is behind the window: shapes there compare only
their :func:`foreground_mask` (icon strokes), never the backdrop.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import uuid

import cv2
import numpy as np

Box = tuple[int, int, int, int]  # x, y, w, h in frame pixels


@dataclass(frozen=True)
class Match:
    box: Box
    similarity: float

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.box
        return x + w / 2, y + h / 2


def crop(image: np.ndarray, box: Box) -> np.ndarray:
    x, y, w, h = box
    return image[max(0, y):max(0, y) + h, max(0, x):max(0, x) + w]


def clamp_box(box: Box, size: tuple[int, int]) -> Box:
    width, height = size
    x, y, w, h = (int(round(value)) for value in box)
    x, y = min(max(0, x), width - 1), min(max(0, y), height - 1)
    return x, y, max(1, min(w, width - x)), max(1, min(h, height - y))


def pixel_similarity(reference: np.ndarray, current: np.ndarray, tolerance: int = 20,
                     mask: np.ndarray | None = None) -> float:
    """Percentage of (masked) pixels within ``tolerance`` on every channel."""
    if reference.size == 0 or current.shape != reference.shape:
        return 0.0
    diff = np.abs(reference.astype(np.int16) - current.astype(np.int16)).max(axis=2)
    matched = diff <= max(0, min(255, int(tolerance)))
    if mask is not None:
        weight = mask > 0
        return float(matched[weight].mean() * 100) if weight.any() else 0.0
    return float(matched.mean() * 100)


def foreground_mask(reference: np.ndarray, threshold: int = 40) -> np.ndarray:
    """Pixels that differ from the crop's border colour: the icon/text, not its backdrop."""
    border = np.concatenate([reference[0], reference[-1], reference[:, 0], reference[:, -1]])
    background = np.median(border, axis=0)
    diff = np.abs(reference.astype(np.int16) - background.astype(np.int16)).max(axis=2)
    return ((diff > threshold) * 255).astype(np.uint8)


def _smooth_for_resampling(image: np.ndarray, sigma: float) -> np.ndarray:
    """Symmetric light blur that removes anti-aliasing differences after DPI resampling."""
    if sigma <= 0:
        return image
    return cv2.GaussianBlur(image, (3, 3), sigma, borderType=cv2.BORDER_REPLICATE)


def locate(reference: np.ndarray, frame: np.ndarray, box: Box, *, tolerance: int = 20,
           radius: int = 0, mask: np.ndarray | None = None, smooth: float = 0.0) -> Match:
    """Best placement of ``reference`` at ``box`` shifted by at most ``radius`` pixels.

    ``smooth`` applies the same light blur to both crops when a non-96-DPI capture
    was normalized to the asset coordinate space; resampling thin icon strokes
    otherwise shifts edge pixels beyond ``tolerance`` and breaks strict matching.
    """
    h, w = reference.shape[:2]
    x, y = box[0], box[1]
    height, width = frame.shape[:2]
    if smooth > 0:
        reference = _smooth_for_resampling(reference, smooth)
    if radius <= 0:
        current = crop(frame, (x, y, w, h))
        if smooth > 0:
            current = _smooth_for_resampling(current, smooth)
        return Match((x, y, w, h), pixel_similarity(reference, current, tolerance, mask))
    x1, y1 = max(0, x - radius), max(0, y - radius)
    x2, y2 = min(width, x + w + radius), min(height, y + h + radius)
    region = frame[y1:y2, x1:x2]
    if region.shape[0] < h or region.shape[1] < w:
        return Match((x, y, w, h), 0.0)
    if smooth > 0:
        region = _smooth_for_resampling(region, smooth)
    scores = cv2.matchTemplate(region, reference, cv2.TM_SQDIFF, mask=_mask3(mask))
    _, _, best, _ = cv2.minMaxLoc(scores)
    placed = (x1 + best[0], y1 + best[1], w, h)
    return Match(placed, pixel_similarity(reference, crop(region, (best[0], best[1], w, h)), tolerance, mask))


def scan(reference: np.ndarray, frame: np.ndarray, region: Box | None = None, *, tolerance: int = 20,
         min_similarity: float = 90.0, limit: int = 20, mask: np.ndarray | None = None) -> list[Match]:
    """Every verified, non-overlapping placement of ``reference`` inside ``region``, best first."""
    h, w = reference.shape[:2]
    rx, ry, rw, rh = region or (0, 0, frame.shape[1], frame.shape[0])
    area = frame[ry:ry + rh, rx:rx + rw]
    if area.shape[0] < h or area.shape[1] < w:
        return []
    scores = cv2.matchTemplate(area, reference, cv2.TM_SQDIFF_NORMED, mask=_mask3(mask))
    scores = np.nan_to_num(scores, nan=1.0, posinf=1.0)
    order = np.argsort(scores, axis=None)
    found: list[Match] = []
    for flat in order[: max(200, limit * 50)]:
        if scores.flat[flat] > 0.25 or len(found) >= limit:
            break
        py, px = np.unravel_index(flat, scores.shape)
        candidate = (rx + int(px), ry + int(py), w, h)
        if any(_overlap(candidate, item.box) > 0.3 for item in found):
            continue
        similarity = pixel_similarity(reference, crop(frame, candidate), tolerance, mask)
        if similarity >= min_similarity:
            found.append(Match(candidate, similarity))
    return sorted(found, key=lambda item: -item.similarity)


def scan_scaled(template: np.ndarray, frame: np.ndarray, region: Box, *, scales=None,
                min_score: float = 0.85) -> Match | None:
    """Best placement of ``template`` at any scale inside ``region`` (normalized correlation).

    For content whose on-screen size is unknown, e.g. an archived image
    thumbnail shown as a chat bubble. ``similarity`` is correlation × 100.
    """
    rx, ry, rw, rh = region
    area = frame[ry:ry + rh, rx:rx + rw]
    best: Match | None = None
    for scale in scales if scales is not None else np.arange(0.3, 2.51, 0.05):
        w, h = int(round(template.shape[1] * scale)), int(round(template.shape[0] * scale))
        if w < 12 or h < 12 or w > area.shape[1] or h > area.shape[0]:
            continue
        resized = cv2.resize(template, (w, h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        scores = cv2.matchTemplate(area, resized, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(scores)
        if score >= min_score and (best is None or score * 100 > best.similarity):
            best = Match((rx + loc[0], ry + loc[1], w, h), float(score * 100))
    return best


def ocr_lines(image: np.ndarray, origin: tuple[int, int] = (0, 0)) -> list[dict]:
    """OCR text lines of ``image`` with boxes translated by ``origin`` (frame pixels)."""
    from backend.core.ocr.preview import run_paddle_ocr_preview
    from backend.core.ocr.spatial_document import extract_ocr_lines
    from backend.core.temp_paths import codeyun_temp_root
    if image.size == 0:
        return []
    path = codeyun_temp_root('wechat-vision', 'ocr') / f'{uuid.uuid4().hex}.png'
    cv2.imwrite(str(path), image)
    try:
        result = run_paddle_ocr_preview(path)
    finally:
        path.unlink(missing_ok=True)
    payload = ((result.get('document') or {}).get('flags') or {}).get('paddleocr_payload') or result
    ox, oy = origin
    return [{**line, 'x': line['x'] + ox, 'y': line['y'] + oy} for line in extract_ocr_lines(payload)]


def text_matches(actual: str, target: str, mode: str = 'contains') -> bool:
    """fanxiu ``ocrMatchMode``: contains / exact / wildcard / regex, whitespace-insensitive."""
    actual, target = re.sub(r'\s+', '', actual or ''), re.sub(r'\s+', '', target or '')
    if not target:
        return False
    if mode == 'exact':
        return actual == target
    if mode == 'regex':
        return re.search(target, actual) is not None
    if mode == 'wildcard':
        pattern = ''.join('.*' if char == '*' else '.' if char == '?' else re.escape(char) for char in target)
        return re.fullmatch(pattern, actual) is not None
    return target in actual


def _mask3(mask: np.ndarray | None) -> np.ndarray | None:
    return None if mask is None else cv2.merge([(mask > 0).astype(np.uint8) * 255] * 3)


def _overlap(a: Box, b: Box) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / float(min(aw * ah, bw * bh) or 1)


def vertical_edges(image: np.ndarray, x_range: tuple[int, int], *, band: tuple[float, float] = (0.3, 0.7),
                   step: int = 8, coverage: float = 0.9) -> list[int]:
    """Columns ``x`` in ``x_range`` where pixel ``x`` -> ``x+1`` changes on ``coverage`` of the rows.

    Only a vertical band of rows is used, so list rows, bubbles and text that
    cross a column at a few heights do not count as a pane boundary.
    """
    height, width = image.shape[:2]
    rows = image[int(height * band[0]):int(height * band[1])].astype(np.int16)
    lo, hi = max(0, x_range[0]), min(width - 1, x_range[1])
    if rows.size == 0 or hi <= lo:
        return []
    diff = np.abs(np.diff(rows[:, lo:hi + 1], axis=1)).sum(axis=2)
    hits = (diff > step).mean(axis=0) >= coverage
    return [lo + int(x) for x in np.flatnonzero(hits)]


def pane_divider(image: np.ndarray, x_range: tuple[int, int], **kwargs) -> int | None:
    """Left-most full-height vertical edge in ``x_range``: the pane boundary, or None."""
    edges = vertical_edges(image, x_range, **kwargs)
    return edges[0] if edges else None


def horizontal_edges(image: np.ndarray, y_range: tuple[int, int], x_range: tuple[int, int], *,
                     step: int = 8, coverage: float = 0.9) -> list[int]:
    """Rows ``y`` in ``y_range`` where pixel ``y`` -> ``y+1`` changes on ``coverage`` of columns ``x_range``."""
    height, width = image.shape[:2]
    cols = image[:, max(0, x_range[0]):min(width, x_range[1])].astype(np.int16)
    lo, hi = max(0, y_range[0]), min(height - 1, y_range[1])
    if cols.size == 0 or hi <= lo:
        return []
    diff = np.abs(np.diff(cols[lo:hi + 1], axis=0)).sum(axis=2)
    return [lo + int(y) for y in np.flatnonzero((diff > step).mean(axis=1) >= coverage)]


def pane_boundary(image: np.ndarray, y_range: tuple[int, int], x_range: tuple[int, int], **kwargs) -> int | None:
    """Top-most full-width horizontal edge in ``y_range``: the message/input boundary, or None."""
    edges = horizontal_edges(image, y_range, x_range, **kwargs)
    return edges[0] if edges else None
