"""Anchor-based automatic category assignment for star-diary notes.

Design
------
* weight >= 2 notes are "anchor" nodes that self-represent a category.
  Their category key equals their own note id (prefixed "anchor:").
* weight == 1 notes are "child" nodes that must be matched to the nearest
  anchor by a proximity + AI boolean check.
* weight <= -1 / 0: no category coloring, existing rules apply.

Proximity rule (child → candidate anchors)
-------------------------------------------
Walk outward from child.start_at in both directions simultaneously.
Backward distance is 1× real seconds; forward distance is 2× real seconds
(future anchors are penalised).  Stop extending a direction if 30 days of
real time elapse without passing any weight>=2 node ("relay rule").
Build a lazy candidate queue ordered by effective distance; ask the local
qwen model for each candidate until one matches or the queue is exhausted.

Colour generation
-----------------
On first anchor creation (or when regenerated) ask ollama/qwen to score
the anchor title+body on three axes: formal (0-1), logistics (0-1),
technical (0-1).  Scale to 0-255 and store as {"r": r, "g": g, "b": b}
in a new custom_field "__anchor_rgb".  The frontend derives c0/c1/c2 from
that value via noteAnchorColor.ts.

Virtual (legacy) anchors
-------------------------
Old category keys are wrapped as virtual anchor keys with prefix "virtual:".
They match by their label string; once the user deletes them the children
fall back to uncategorized.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import String, cast
from sqlmodel import Session, or_, select

from backend.core.ai.chat import chat_with_provider, OllamaClientError
from backend.core.settings import get_settings
from backend.models import AppSetting, NoteNode
from backend.core.notes.semantics import NOTE_CATEGORY_UNCATEGORIZED, build_note_category_palette_setting_key, normalize_note_categories

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

ANCHOR_CATEGORY_PREFIX = "anchor:"
VIRTUAL_CATEGORY_PREFIX = "virtual:"
ANCHOR_RGB_FIELD = "__anchor_rgb"
ANCHOR_CATEGORY_KEY_FIELD = "__anchor_category_key"
DORMANT_ANCHORS_FIELD = "__dormant_anchor_categories"
MANUAL_CATEGORY_FIELD = "__anchor_category_manual"
LEGACY_ANCHOR_PLACEHOLDER = "#606266"

RELAY_WINDOW_SECONDS = 30 * 24 * 3600          # 30 calendar days
FORWARD_PENALTY = 2.0                           # future anchors cost twice
MATCH_CACHE_FIELD = "__anchor_match_cache"      # stored on the child note

OLLAMA_CATEGORY_COLOR_MODEL = "qwen3.5:4b"     # matches installed model
OLLAMA_CATEGORY_MATCH_MODEL = "qwen3.5:4b"
OLLAMA_TIMEOUT = 30.0

# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_custom_field(note: NoteNode, key: str) -> Any:
    for row in (note.custom_fields or []):
        if isinstance(row, (list, tuple)) and len(row) >= 2 and row[0] == key:
            return row[2] if len(row) >= 3 else None
        if isinstance(row, dict) and row.get("key") == key:
            return row.get("value")
    return None


def _set_custom_field(note: NoteNode, key: str, value: Any) -> None:
    rows: list = list(note.custom_fields or [])
    for i, row in enumerate(rows):
        if isinstance(row, (list, tuple)) and len(row) >= 2 and row[0] == key:
            rows[i] = [key, type(value).__name__, value]
            note.custom_fields = rows
            return
        if isinstance(row, dict) and row.get("key") == key:
            rows[i] = {"key": key, "value": value}
            note.custom_fields = rows
            return
    rows.append([key, type(value).__name__, value])
    note.custom_fields = rows


def _remove_anchor_fields(fields: list, *keys: str) -> list:
    return [row for row in fields if (
        row.get("key") if isinstance(row, dict) else row[0] if isinstance(row, (list, tuple)) and row else None
    ) not in keys]


def preserve_anchor_category_metadata(note: NoteNode, updates: dict, *, explicit: bool) -> None:
    """Only a category edit can override a saved anchor relationship."""
    if not explicit and "custom_fields" not in updates:
        return
    managed = [DORMANT_ANCHORS_FIELD, MANUAL_CATEGORY_FIELD]
    if explicit:
        managed.extend((ANCHOR_CATEGORY_KEY_FIELD, MATCH_CACHE_FIELD))
        if int(note.weight or 0) < 2:
            managed.append(ANCHOR_RGB_FIELD)
    fields = _remove_anchor_fields(list(updates.get("custom_fields", note.custom_fields) or []), *managed)
    if explicit:
        fields.append([MANUAL_CATEGORY_FIELD, "boolean", True])
    else:
        for key in managed:
            if (value := _get_custom_field(note, key)) is not None:
                fields.append([key, type(value).__name__, value])
    updates["custom_fields"] = fields


def _apply_anchor_taxonomy(note: NoteNode, categories: list) -> None:
    from backend.core.notes.mutations import _build_legacy_fields_from_taxonomy, append_note_history

    fields = _build_legacy_fields_from_taxonomy(
        categories, NOTE_CATEGORY_UNCATEGORIZED, note.note_form, note.note_scene or note.note_kind,
    )
    append_note_history(note, fields, int(time.time()))
    for field, value in fields.items():
        setattr(note, field, value)


def validate_anchor_assignments(session: Session, user_id: int, categories: list) -> None:
    """Reject stale selection of a deleted or demoted anchor."""
    from fastapi import HTTPException

    ids = {item["key"].removeprefix(ANCHOR_CATEGORY_PREFIX) for item in categories
           if item["key"].startswith(ANCHOR_CATEGORY_PREFIX)}
    if not ids:
        return
    active = set(session.exec(select(NoteNode.id).where(
        NoteNode.user_id == user_id, NoteNode.id.in_(ids), NoteNode.weight >= 2,
        or_(NoteNode.deleted_at.is_(None), NoteNode.deleted_at <= 0),
    )).all())
    if ids - active:
        raise HTTPException(status_code=409, detail="锚点分类已失效，请重新选择")


def stage_anchor_lifecycle(session: Session, anchor: NoteNode, *, active: bool, deleted: bool = False) -> list[NoteNode]:
    """Update dependent categories in the same transaction as the anchor change."""
    key = f"{ANCHOR_CATEGORY_PREFIX}{anchor.id}"
    if active:
        register_anchor_as_category(session, anchor)
    else:
        categories = normalize_note_categories(anchor.note_categories, anchor.primary_category)
        if any(item["key"] == key for item in categories):
            _apply_anchor_taxonomy(anchor, [item for item in categories if item["key"] != key])
        if deleted:
            row = session.get(AppSetting, build_note_category_palette_setting_key(anchor.user_id))
            if row is not None and isinstance(row.value, dict):
                row.value = {**row.value, "items": [item for item in row.value.get("items", []) if item.get("key") != key]}
                row.updated_at = time.time()
                session.add(row)

    dependents = session.exec(select(NoteNode).where(NoteNode.user_id == anchor.user_id, NoteNode.id != anchor.id,
        or_(NoteNode.primary_category == key, cast(NoteNode.note_categories, String).contains(key),
            cast(NoteNode.custom_fields, String).contains(key)))).all()
    changed = []
    for child in dependents:
        categories = normalize_note_categories(child.note_categories, child.primary_category)
        category = next((item for item in categories if item["key"] == key), None)
        dormant = dict(_get_custom_field(child, DORMANT_ANCHORS_FIELD) or {})
        matched = _get_custom_field(child, ANCHOR_CATEGORY_KEY_FIELD) == key
        match_cache = _load_match_cache(child) if deleted else {}
        if active:
            if key not in dormant:
                continue
            if category is None:
                categories = [item for item in categories if item["key"] != NOTE_CATEGORY_UNCATEGORIZED]
                categories.append({"key": key, "weight": dormant[key]})
            del dormant[key]
        elif category or key in dormant or matched or (deleted and match_cache.get(key)):
            categories = [item for item in categories if item["key"] != key]
            if deleted:
                was_linked = bool(category or key in dormant or matched)
                dormant.pop(key, None)
                if matched:
                    child.custom_fields = _remove_anchor_fields(child.custom_fields or [], ANCHOR_CATEGORY_KEY_FIELD)
                if was_linked:
                    # Restoring the original note must not reapply an old automatic match.
                    match_cache[key] = False
                    _save_match_cache(child, match_cache)
                elif match_cache.pop(key, None) is not None:
                    _save_match_cache(child, match_cache)
            elif category or matched:
                dormant[key] = category["weight"] if category else 100
            if int(child.weight or 0) < 2 and (category or matched):
                child.custom_fields = _remove_anchor_fields(child.custom_fields or [], ANCHOR_RGB_FIELD)
        else:
            continue
        child.custom_fields = _remove_anchor_fields(child.custom_fields or [], DORMANT_ANCHORS_FIELD)
        if dormant:
            _set_custom_field(child, DORMANT_ANCHORS_FIELD, dormant)
        _apply_anchor_taxonomy(child, categories)
        child.version = max(int(child.version or 1), 1) + 1
        child.updated_at = time.time()
        session.add(child)
        changed.append(child)
    return changed


def _note_text_snippet(note: NoteNode, max_chars: int = 400) -> str:
    import re
    title = (note.title or "").strip()
    raw = (note.content or "").strip()
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"\s+", " ", text).strip()
    snippet = text[:max_chars]
    return f"{title}\n{snippet}".strip()


def _ollama_config() -> dict[str, Any]:
    settings = get_settings()
    return {
        "provider_id": "ollama",
        "base_url": settings.ollama_base_url,
        "api_key": None,
    }


# ── Color generation ─────────────────────────────────────────────────────────

def generate_anchor_rgb(note: NoteNode) -> dict[str, int] | None:
    """Ask qwen to score an anchor on three semantic axes → {r, g, b}."""
    snippet = _note_text_snippet(note, 600)
    system = (
        "你是一个笔记语义分析助手，只能输出 JSON，不要输出任何其他文字或代码块。"
        "根据笔记标题和摘要，给出三个 0.1 到 1.0 之间的浮点评分（不允许全部为 0）：\n"
        "  formal: 对外性质/标准化/正式工作程度（0.1=纯私人/内部，1.0=对外发布/正式工作）\n"
        "  logistics: 后勤/杂务/中介性质程度（0.1=基本无琐碎后勤，1.0=纯后勤/杂事/协调）\n"
        "  technical: 技术性工作强度（0.1=非技术，1.0=高强度技术工作；编程开发类一般在 0.6 以上）\n"
        '输出格式固定为纯 JSON：{"formal": 0.3, "logistics": 0.1, "technical": 0.7}'
    )
    user = f"笔记内容：\n{snippet}"
    cfg = _ollama_config()
    try:
        resp = chat_with_provider(
            **cfg,
            model=OLLAMA_CATEGORY_COLOR_MODEL,
            messages=[{"role": "user", "content": user}],
            system_prompt=system,
            timeout_seconds=OLLAMA_TIMEOUT,
        )
        raw = str(resp.get("content") or "").strip()
        import re as _re
        m = _re.search(r"\{[^}]+\}", raw)
        if not m:
            return None
        data = json.loads(m.group())
        def _scale(key: str) -> int:
            v = float(data.get(key, 0.0))
            # floor at 25 to avoid near-black colors from all-zero responses
            return max(25, min(255, round(v * 255)))
        return {"r": _scale("formal"), "g": _scale("logistics"), "b": _scale("technical")}
    except Exception as exc:
        logger.warning("anchor color generation failed for %s: %s", note.id, exc)
        return None


# ── Proximity candidate queue ─────────────────────────────────────────────────

@dataclass(order=True)
class _Candidate:
    effective_dist: float
    note_id: str = field(compare=False)
    category_key: str = field(compare=False)
    snippet: str = field(compare=False)


def _build_candidate_queue(
    session: Session,
    child: NoteNode,
    user_id: int,
) -> list[_Candidate]:
    """Return anchors ordered by effective distance, respecting relay rule."""
    t0 = child.start_at

    # Load all weight>=2 notes for this user (we filter in Python to avoid
    # complex SQL; the total count is bounded by the user's diary size).
    rows = session.exec(
        select(NoteNode).where(
            NoteNode.user_id == user_id,
            NoteNode.deleted_at.is_(None),
            NoteNode.weight >= 2,
        )
    ).all()

    # Sort backward candidates (start_at < t0) and forward candidates separately.
    backward = sorted(
        [r for r in rows if r.start_at < t0],
        key=lambda r: t0 - r.start_at,       # ascending real distance
    )
    forward = sorted(
        [r for r in rows if r.start_at >= t0],
        key=lambda r: r.start_at - t0,
    )

    candidates: list[_Candidate] = []

    # Walk backward with relay check.
    last_bt = t0
    for anchor in backward:
        real_dist = t0 - anchor.start_at
        gap = last_bt - anchor.start_at
        if gap > RELAY_WINDOW_SECONDS:
            break
        last_bt = anchor.start_at
        eff = real_dist
        key = f"{ANCHOR_CATEGORY_PREFIX}{anchor.id}"
        candidates.append(_Candidate(eff, str(anchor.id), key, _note_text_snippet(anchor)))

    # Walk forward with relay check (double penalty).
    last_ft = t0
    for anchor in forward:
        real_dist = anchor.start_at - t0
        gap = anchor.start_at - last_ft
        if gap > RELAY_WINDOW_SECONDS / FORWARD_PENALTY:
            break
        last_ft = anchor.start_at
        eff = real_dist * FORWARD_PENALTY
        key = f"{ANCHOR_CATEGORY_PREFIX}{anchor.id}"
        candidates.append(_Candidate(eff, str(anchor.id), key, _note_text_snippet(anchor)))

    candidates.sort()
    return candidates


def list_diary_category_anchors(
    session: Session, *, user_id: int, start_at: float, limit: int = 18,
) -> list[NoteNode]:
    """Shortlist active anchors near a generated diary entry, in proximity order."""
    base = select(NoteNode).where(NoteNode.user_id == user_id,
                                  NoteNode.deleted_at.is_(None), NoteNode.weight >= 2)
    before = session.exec(base.where(NoteNode.start_at < start_at,
                                     NoteNode.start_at >= start_at - RELAY_WINDOW_SECONDS)
                          .order_by(NoteNode.start_at.desc(), NoteNode.id).limit(limit)).all()
    after = session.exec(base.where(NoteNode.start_at >= start_at,
                                    NoteNode.start_at <= start_at + RELAY_WINDOW_SECONDS / FORWARD_PENALTY)
                         .order_by(NoteNode.start_at, NoteNode.id).limit(limit)).all()
    return sorted([*before, *after], key=lambda note: (
        abs(note.start_at - start_at) * (FORWARD_PENALTY if note.start_at > start_at else 1),
        -note.weight, str(note.id),
    ))[:limit]


# ── AI boolean match ──────────────────────────────────────────────────────────

def _ask_qwen_match(child_snippet: str, anchor_snippet: str) -> bool:
    system = (
        "你是一个笔记分类助手，只能回答 yes 或 no。"
        "判断「子节点」是否属于「锚点节点」所代表的工作类别。"
        "仅凭语义和领域判断，不要因为时间接近就判定属于。"
        '回答格式固定为：{"match": true} 或 {"match": false}'
    )
    user = (
        f"锚点节点（代表某个工作领域）：\n{anchor_snippet}\n\n"
        f"子节点（待分类）：\n{child_snippet}"
    )
    cfg = _ollama_config()
    try:
        resp = chat_with_provider(
            **cfg,
            model=OLLAMA_CATEGORY_MATCH_MODEL,
            messages=[{"role": "user", "content": user}],
            system_prompt=system,
            timeout_seconds=OLLAMA_TIMEOUT,
        )
        raw = str(resp.get("content") or "").strip().lower()
        import re as _re
        m = _re.search(r'"match"\s*:\s*(true|false)', raw)
        if m:
            return m.group(1) == "true"
        return "true" in raw and "false" not in raw
    except Exception as exc:
        logger.warning("anchor match query failed: %s", exc)
        return False


# ── Match cache helpers ───────────────────────────────────────────────────────

def _load_match_cache(note: NoteNode) -> dict[str, bool]:
    raw = _get_custom_field(note, MATCH_CACHE_FIELD)
    if isinstance(raw, dict):
        return {str(k): bool(v) for k, v in raw.items()}
    return {}


def _save_match_cache(note: NoteNode, cache: dict[str, bool]) -> None:
    _set_custom_field(note, MATCH_CACHE_FIELD, cache)


# ── Public entry points ───────────────────────────────────────────────────────

def assign_anchor_category_for_child(
    session: Session,
    child: NoteNode,
    *,
    force: bool = False,
) -> str | None:
    """Find and persist the best anchor category for a weight==1 note.

    Returns the matched category key (e.g. "anchor:<note_id>") or None.
    Does NOT commit — caller is responsible for session.commit().
    """
    if int(child.weight or 0) != 1:
        return None
    if (_get_custom_field(child, MANUAL_CATEGORY_FIELD) or _get_custom_field(child, DORMANT_ANCHORS_FIELD)):
        return None

    existing = _get_custom_field(child, ANCHOR_CATEGORY_KEY_FIELD)
    if existing and not force:
        return str(existing)
    if not force and any(item["key"].startswith(ANCHOR_CATEGORY_PREFIX)
                         for item in normalize_note_categories(child.note_categories, child.primary_category)):
        return None

    version = int(child.version or 1)
    child_snippet = _note_text_snippet(child)
    cache = _load_match_cache(child)
    candidates = _build_candidate_queue(session, child, child.user_id)

    matched_key: str | None = None
    for cand in candidates:
        if cand.category_key in cache:
            if cache[cand.category_key]:
                matched_key = cand.category_key
                break
            continue
        result = _ask_qwen_match(child_snippet, cand.snippet)
        cache[cand.category_key] = result
        if result:
            matched_key = cand.category_key
            break

    from backend.core.notes.mutations import claim_note_version

    # AI runs outside the write transaction. A manual edit made in the meantime wins.
    if not claim_note_version(session, child, version):
        return None
    child.version = version + 1
    child.updated_at = time.time()
    if matched_key:
        anchor = session.get(NoteNode, matched_key.removeprefix(ANCHOR_CATEGORY_PREFIX), populate_existing=True)
        if anchor is None or anchor.user_id != child.user_id or anchor.deleted_at or int(anchor.weight or 0) < 2:
            cache.pop(matched_key, None)
            matched_key = None
        else:
            ensure_anchor_category_palette(session, anchor)
            cats = [c for c in normalize_note_categories(child.note_categories, child.primary_category)
                    if c["key"] != NOTE_CATEGORY_UNCATEGORIZED and not c["key"].startswith(ANCHOR_CATEGORY_PREFIX)]
            _apply_anchor_taxonomy(child, [{"key": matched_key, "weight": 100}, *cats])
            child.custom_fields = _remove_anchor_fields(child.custom_fields or [], ANCHOR_RGB_FIELD)

    _save_match_cache(child, cache)
    _set_custom_field(child, ANCHOR_CATEGORY_KEY_FIELD, matched_key)
    return matched_key


# ── Python-side color derivation (mirrors noteAnchorColor.ts) ─────────────────

def _rgb_to_hsl(r: int, g: int, b: int) -> tuple[float, float, float]:
    r_, g_, b_ = r / 255, g / 255, b / 255
    mx, mn = max(r_, g_, b_), min(r_, g_, b_)
    l = (mx + mn) / 2
    if mx == mn:
        return 0.0, 0.0, l
    d = mx - mn
    s = d / (2 - mx - mn) if l > 0.5 else d / (mx + mn)
    if mx == r_:
        h = ((g_ - b_) / d + (6 if g_ < b_ else 0)) / 6
    elif mx == g_:
        h = ((b_ - r_) / d + 2) / 6
    else:
        h = ((r_ - g_) / d + 4) / 6
    return h, s, l


def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    if s == 0:
        v = round(l * 255)
        return v, v, v
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def hue2rgb(t: float) -> float:
        if t < 0: t += 1
        if t > 1: t -= 1
        if t < 1/6: return p + (q - p) * 6 * t
        if t < 1/2: return q
        if t < 2/3: return p + (q - p) * (2/3 - t) * 6
        return p

    return (round(hue2rgb(h + 1/3) * 255),
            round(hue2rgb(h) * 255),
            round(hue2rgb(h - 1/3) * 255))


def _relative_luminance(r: int, g: int, b: int) -> float:
    def lin(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    return lin(r) * 0.2126 + lin(g) * 0.7152 + lin(b) * 0.0722


def _contrast_vs_white(r: int, g: int, b: int) -> float:
    return 1.05 / (_relative_luminance(r, g, b) + 0.05)


def _darken_to_contrast(r: int, g: int, b: int, min_contrast: float) -> str:
    if _contrast_vs_white(r, g, b) >= min_contrast:
        return f"#{r:02x}{g:02x}{b:02x}"
    h, s, l = _rgb_to_hsl(r, g, b)
    lo, hi = 0.0, l
    for _ in range(24):
        mid = (lo + hi) / 2
        rr, gg, bb = _hsl_to_rgb(h, s, mid)
        if _contrast_vs_white(rr, gg, bb) >= min_contrast:
            lo = mid
        else:
            hi = mid
    rr, gg, bb = _hsl_to_rgb(h, s, lo)
    return f"#{rr:02x}{gg:02x}{bb:02x}"


def _anchor_hue(key: str) -> float:
    """FNV-1a maps an anchor ID to a stable hue, independently of saturation."""
    value = 2166136261
    for byte in key.encode("utf-8"):
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return (value % 360) / 360


def _anchor_placeholder_color(key: str) -> str:
    return _darken_to_contrast(*_hsl_to_rgb(_anchor_hue(key), 0.65, 0.40), 4.5)


def derive_anchor_c0_hex(rgb: dict[str, int], *, key: str = "") -> str:
    """Compute the c0 foreground color from stored RGB scores (Python mirror of TS logic)."""
    r, g, b = rgb.get("r", 25), rgb.get("g", 25), rgb.get("b", 25)
    h, s, raw_l = _rgb_to_hsl(r, g, b)
    if s < 0.15 and key:
        h = _anchor_hue(key)
    s0 = max(s, 0.50)
    l0 = min(max(raw_l, 0.30), 0.45)
    rr, gg, bb = _hsl_to_rgb(h, s0, l0)
    return _darken_to_contrast(rr, gg, bb, 4.5)


def derive_anchor_c2_hex(rgb: dict[str, int], *, key: str = "") -> str:
    """Compute c2 background tint."""
    r, g, b = rgb.get("r", 25), rgb.get("g", 25), rgb.get("b", 25)
    h, s, _ = _rgb_to_hsl(r, g, b)
    if s < 0.15 and key:
        h = _anchor_hue(key)
    rr, gg, bb = _hsl_to_rgb(h, max(0.20, min(s * 0.40, 0.32)), 0.94)
    return f"#{rr:02x}{gg:02x}{bb:02x}"


# ── Anchor self-registration ──────────────────────────────────────────────────

def register_anchor_as_category(session: Session, anchor: NoteNode) -> bool:
    """Set anchor's primary_category to 'anchor:<id>' and add palette entry.

    Safe to call multiple times — only acts when category key is not yet set.
    Does NOT commit.
    """
    if int(anchor.weight or 0) < 2:
        return False

    anchor_key = f"{ANCHOR_CATEGORY_PREFIX}{anchor.id}"

    # The palette label is projected from the live anchor title on read.
    if anchor.primary_category == anchor_key:
        ensure_anchor_category_palette(session, anchor)
        return False
    categories = [item for item in normalize_note_categories(anchor.note_categories, anchor.primary_category)
                  if item["key"] not in (anchor_key, NOTE_CATEGORY_UNCATEGORIZED)]
    _apply_anchor_taxonomy(anchor, [{"key": anchor_key, "weight": 100}, *categories])
    ensure_anchor_category_palette(session, anchor)
    return True


def ensure_anchor_category_palette(session: Session, anchor: NoteNode) -> str:
    """Expose an anchor's title as a category without editing the source note."""
    anchor_key = f"{ANCHOR_CATEGORY_PREFIX}{anchor.id}"
    rgb = _get_custom_field(anchor, ANCHOR_RGB_FIELD)
    placeholder = _anchor_placeholder_color(anchor_key)
    c0 = derive_anchor_c0_hex(rgb, key=anchor_key) if rgb else placeholder

    # Add palette entry for this user.
    palette_key = build_note_category_palette_setting_key(int(anchor.user_id))
    row = session.get(AppSetting, palette_key)
    if row is None:
        row = AppSetting(key=palette_key, value={"items": []})
    items: list[dict] = list((row.value or {}).get("items", []))
    index = next((i for i, item in enumerate(items) if item.get("key") == anchor_key), None)
    if index is not None:
        existing_color = str(items[index].get("color") or "").lower()
        if existing_color == c0 or existing_color not in ("", LEGACY_ANCHOR_PLACEHOLDER, placeholder):
            return anchor_key
        items[index] = {**items[index], "color": c0}
    else:
        items.append({
            "key": anchor_key,
            "label": (anchor.title or "").strip() or anchor_key,
            "color": c0,
            "description": "",
            "order": 500,
            "builtin": False,
            "source": "custom",
            "generated_from_color": None,
            "usage_count": 0,
        })
    row.value = {**(row.value or {}), "items": items}
    row.updated_at = time.time()
    session.add(row)

    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(row, "value")
    return anchor_key


def refresh_anchor_category_colors(db_bind: Any, *, user_id: int) -> int:
    """Refresh old gray placeholders from their anchors without touching note data."""
    with Session(db_bind) as session:
        row = session.get(AppSetting, build_note_category_palette_setting_key(user_id))
        palette = (row.value or {}).get("items", []) if row else []
        ids = {item["key"].removeprefix(ANCHOR_CATEGORY_PREFIX) for item in palette
               if item["key"].startswith(ANCHOR_CATEGORY_PREFIX)
               and str(item.get("color") or "").lower() == LEGACY_ANCHOR_PLACEHOLDER}
        if not ids:
            return 0
        anchors = session.exec(select(NoteNode).where(NoteNode.user_id == user_id, NoteNode.id.in_(ids),
            NoteNode.deleted_at.is_(None), NoteNode.weight >= 2)).all()
        for anchor in anchors:
            ensure_anchor_category_palette(session, anchor)
        session.commit()
        return len(anchors)



    """Generate and store the semantic RGB for a weight>=2 anchor.

    Returns True if the value was written, False if already present (use
    force=True via caller deletion of the field to regenerate).
    Does NOT commit.
    """
    if int(anchor.weight or 0) < 2:
        return False
    existing = _get_custom_field(anchor, ANCHOR_RGB_FIELD)
    if existing is not None:
        return False
    rgb = generate_anchor_rgb(anchor)
    if rgb is None:
        return False
    _set_custom_field(anchor, ANCHOR_RGB_FIELD, rgb)
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(anchor, "custom_fields")
    return True


# ── Background sweep triggered when a new anchor is created ──────────────────

def _sweep_unmatched_children_near_anchor(
    db_bind: Any,
    anchor_id: str,
    user_id: int,
) -> None:
    """Background task: try to match nearby unmatched weight==1 notes."""
    from sqlmodel import Session as _Session
    with _Session(db_bind) as session:
        anchor = session.get(NoteNode, anchor_id)
        if anchor is None or int(anchor.weight or 0) < 2:
            return
        t0 = anchor.start_at
        window = RELAY_WINDOW_SECONDS
        nearby = session.exec(
            select(NoteNode).where(
                NoteNode.user_id == user_id,
                NoteNode.deleted_at.is_(None),
                NoteNode.weight == 1,
                NoteNode.start_at >= t0 - window,
                NoteNode.start_at <= t0 + window / FORWARD_PENALTY,
            )
        ).all()

        for child in nearby:
            existing = _get_custom_field(child, ANCHOR_CATEGORY_KEY_FIELD)
            if existing:
                continue  # already matched — leave it alone
            try:
                assign_anchor_category_for_child(session, child)
                session.commit()
            except Exception as exc:
                session.rollback()
                logger.warning("sweep match failed for child %s: %s", child.id, exc)


def enqueue_anchor_sweep(anchor_id: str, user_id: int, db_bind: Any) -> None:
    """Enqueue a background sweep without blocking the HTTP response."""
    from backend.core.jobs.executor import background_task_queue
    background_task_queue.enqueue(
        f"anchor_sweep:{anchor_id}",
        _sweep_unmatched_children_near_anchor,
        db_bind,
        anchor_id,
        user_id,
    )


def enqueue_anchor_category_assign(note_id: str, user_id: int, db_bind: Any) -> None:
    """Assign anchor category for a single weight==1 note in background."""
    def _run(bind: Any, nid: str) -> None:
        from sqlmodel import Session as _Session
        with _Session(bind) as session:
            child = session.get(NoteNode, nid)
            if child is None or int(child.weight or 0) != 1:
                return
            try:
                assign_anchor_category_for_child(session, child)
                session.commit()
            except Exception as exc:
                session.rollback()
                logger.warning("background assign failed for %s: %s", nid, exc)

    from backend.core.jobs.executor import background_task_queue
    background_task_queue.enqueue(
        f"anchor_assign:{note_id}",
        _run,
        db_bind,
        note_id,
    )


def enqueue_anchor_color_generation(anchor_id: str, db_bind: Any) -> None:
    """Generate anchor RGB in background after creation."""
    def _run(bind: Any, note_id: str) -> None:
        from sqlmodel import Session as _Session
        with _Session(bind) as session:
            anchor = session.get(NoteNode, note_id)
            if anchor is None:
                return
            changed = generate_anchor_color_field(session, anchor)
            if changed:
                ensure_anchor_category_palette(session, anchor)
                anchor.updated_at = time.time()
                session.add(anchor)
                session.commit()

    from backend.core.jobs.executor import background_task_queue
    background_task_queue.enqueue(
        f"anchor_color:{anchor_id}",
        _run,
        db_bind,
        anchor_id,
    )
