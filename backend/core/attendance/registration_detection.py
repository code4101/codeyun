"""Registration identity evidence and candidate ranking shared by sheet actions.

Document projection is local; identity lookups use the existing attendance
master-data provider and retain its failure-to-empty behavior. No HTTP dependency."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

# Resolve the configured external provider before importing its contracts.
ensure_attendance_engine_importable()

from xlsln.kq5034.engine.monthly_template_rules import NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN

from backend.db import engine
from backend.core.notes.sheet_document import (
    _coerce_formula_number,
    extract_document_rows,
    normalize_document_columns,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    _strip_legacy_text_prefix,
)

class NoteSheetRegistrationUserIdDetectionCandidate(BaseModel):
    user_id: str
    video_count: int = 0
    clockin_count: int = 0
    evidence: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "low"

def _document_dict_rows_for_detection(document_json: dict[str, Any]) -> list[dict[str, Any]]:
    normalized = _normalize_document_json(document_json)
    columns = normalize_document_columns(normalized)
    rows = [_normalize_sheet_row(row, len(columns)) for row in extract_document_rows(normalized)]
    return [dict(zip(columns, row)) for row in rows]

def _candidate_progress_total(candidate: NoteSheetRegistrationUserIdDetectionCandidate) -> int:
    return int(candidate.video_count or 0) + int(candidate.clockin_count or 0)

def _normalize_detection_phone(value: Any) -> str:
    text = re.sub(r"\D+", "", _strip_legacy_text_prefix(value))
    return text if len(text) >= 7 else ""

def _normalize_detection_label(value: Any) -> str:
    return re.sub(r"[\s_\-—－]+", "", _normalize_sheet_text(value)).lower()

def _registration_detection_student_label_variants(value: Any) -> set[str]:
    text = _normalize_sheet_text(value)
    if not text:
        return set()
    variants = {text, text.replace("_", "-"), text.replace("-", "_"), text.replace("_", ""), text.replace("-", "")}
    compact = _normalize_detection_label(text)
    if compact:
        variants.add(compact)
    return {item for item in variants if item}

def append_registration_detection_note(row: list[Any], indexes: dict[str, int], message: str) -> None:
    """Replace the detection note in place, preserving unrelated reference lines."""
    index = indexes.get("参考信息")
    if index is None:
        return
    current = _normalize_sheet_text(row[index])
    lines = [line for line in current.splitlines() if not line.startswith("检测用户ID：")]
    lines.append(f"检测用户ID：{message}")
    row[index] = "\n".join(line for line in lines if line).strip()

def collect_registration_course_user_progress(
    video_document: dict[str, Any] | None,
    clockin_document: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Aggregate participation and identity evidence from the two course documents."""
    progress: dict[str, dict[str, Any]] = {}

    def ensure(user_id: str) -> dict[str, Any]:
        item = progress.setdefault(user_id, {"video_count": 0, "clockin_count": 0, "labels": set()})
        return item

    for row in _document_dict_rows_for_detection(video_document or {}):
        user_id = _normalize_sheet_text(row.get("user_id2") or row.get("用户ID") or row.get("user_id"))
        if not user_id:
            continue
        activity_fields = {
            "study_state",
            "state",
            "progress",
            "stay_seconds",
            "cum_seconds",
            "studio_seconds",
            "playback_seconds",
        }
        has_activity_fields = bool(activity_fields.intersection(row))
        state_text = _normalize_sheet_text(row.get("study_state") or row.get("state"))
        numeric_activity = any(
            (number := _coerce_formula_number(row.get(field))) is not None and number > 0
            for field in ("progress", "stay_seconds", "cum_seconds", "studio_seconds", "playback_seconds")
        )
        if has_activity_fields and "完成" not in state_text and not numeric_activity:
            continue
        item = ensure(user_id)
        item["video_count"] = int(item.get("video_count") or 0) + 1
        for key in ("remark_nm", "nickname", "用户昵称", "姓名", "微信昵称"):
            label = _normalize_sheet_text(row.get(key))
            if label:
                item["labels"].add(label)

    for row in _document_dict_rows_for_detection(clockin_document or {}):
        user_id = _normalize_sheet_text(row.get("user_id2") or row.get("用户ID") or row.get("user_id"))
        if not user_id:
            continue
        item = ensure(user_id)
        item["clockin_count"] = int(item.get("clockin_count") or 0) + 1
        extra = row.get("extra")
        if isinstance(extra, str) and extra.strip():
            try:
                extra = json.loads(extra)
            except json.JSONDecodeError:
                extra = {}
        if not isinstance(extra, dict):
            extra = {}
        for key in ("nickname", "remark_nm", "groupname", "extra_姓名", "extra_打卡昵称", "姓名", "微信昵称"):
            label = _normalize_sheet_text(row.get(key))
            if label:
                item["labels"].add(label)
        for key in ("姓名", "打卡昵称", "备注名"):
            label = _normalize_sheet_text(extra.get(key))
            if label:
                item["labels"].add(label)
        groups = item.setdefault("groups", set())
        for value in (row.get("groupname"), extra.get("打卡分组")):
            group = _normalize_sheet_text(value)
            if group:
                groups.add(group)
    return progress

def _query_registration_detection_user_ids_by_phone(phone: str) -> list[str]:
    if not phone:
        return []
    try:
        from backend.core.attendance.master_data import find_user_ids_by_phone

        with Session(engine) as session:
            return find_user_ids_by_phone(session, phone)
    except Exception:
        return []

def _query_registration_detection_user_ids_by_names(names: list[str]) -> list[str]:
    if not names:
        return []
    try:
        from backend.core.attendance.master_data import find_active_user_ids_by_names

        with Session(engine) as session:
            return find_active_user_ids_by_names(session, names)
    except Exception:
        return []

def _make_registration_detection_candidate(
    user_id: str,
    progress: dict[str, dict[str, Any]],
    *,
    evidence: list[str],
    confidence: Literal["high", "medium", "low"],
) -> NoteSheetRegistrationUserIdDetectionCandidate | None:
    user_progress = progress.get(user_id)
    if not user_progress:
        return None
    video_count = int(user_progress.get("video_count") or 0)
    clockin_count = int(user_progress.get("clockin_count") or 0)
    if video_count + clockin_count <= 0:
        return None
    return NoteSheetRegistrationUserIdDetectionCandidate(
        user_id=user_id,
        video_count=video_count,
        clockin_count=clockin_count,
        evidence=evidence,
        confidence=confidence,
    )

def _merge_registration_detection_candidates(
    candidates: list[NoteSheetRegistrationUserIdDetectionCandidate],
) -> list[NoteSheetRegistrationUserIdDetectionCandidate]:
    by_user_id: dict[str, NoteSheetRegistrationUserIdDetectionCandidate] = {}
    rank = {"low": 0, "medium": 1, "high": 2}
    for candidate in candidates:
        existing = by_user_id.get(candidate.user_id)
        if existing is None:
            by_user_id[candidate.user_id] = candidate
            continue
        existing.video_count = max(existing.video_count, candidate.video_count)
        existing.clockin_count = max(existing.clockin_count, candidate.clockin_count)
        for evidence in candidate.evidence:
            if evidence not in existing.evidence:
                existing.evidence.append(evidence)
        if rank[candidate.confidence] > rank[existing.confidence]:
            existing.confidence = candidate.confidence
    return sorted(
        by_user_id.values(),
        key=lambda item: (rank[item.confidence], _candidate_progress_total(item)),
        reverse=True,
    )

def build_registration_user_id_detection_candidates(
    row_map: dict[str, Any],
    progress: dict[str, dict[str, Any]],
) -> list[NoteSheetRegistrationUserIdDetectionCandidate]:
    """Rank participating identities by phone, student label and name evidence.

    Master-data lookups are read-only and retain the existing empty-on-failure
    behavior. Callers own selection, permissions and any eventual sheet writes.
    """
    candidates: list[NoteSheetRegistrationUserIdDetectionCandidate] = []
    phones = [
        ("手机号", _normalize_detection_phone(row_map.get("手机号"))),
        ("错误手机号", _normalize_detection_phone(row_map.get("错误手机号"))),
    ]
    for field, phone in phones:
        if not phone:
            continue
        for user_id in _query_registration_detection_user_ids_by_phone(phone):
            candidate = _make_registration_detection_candidate(
                user_id,
                progress,
                evidence=[f"{field}命中 {phone}"],
                confidence="high",
            )
            if candidate is not None:
                candidates.append(candidate)

    student_variants = _registration_detection_student_label_variants(
        row_map.get(NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN) or row_map.get("学号")
    )
    if student_variants:
        normalized_variants = {_normalize_detection_label(variant) for variant in student_variants}
        for user_id, item in progress.items():
            labels = {_normalize_detection_label(label) for label in item.get("labels") or []}
            if labels and any(
                variant and any(variant in label for label in labels)
                for variant in normalized_variants
            ):
                candidate = _make_registration_detection_candidate(
                    user_id,
                    progress,
                    evidence=["课程数据昵称/备注命中学号"],
                    confidence="high",
                )
                if candidate is not None:
                    candidates.append(candidate)

    identity_labels = {
        _normalize_detection_label(row_map.get("姓名")),
        _normalize_detection_label(row_map.get("微信昵称")),
        _normalize_detection_label(row_map.get("昵称")),
    }
    identity_labels.discard("")
    if identity_labels:
        identity_values = list(
            dict.fromkeys(
                _normalize_sheet_text(row_map.get(field))
                for field in ("姓名", "微信昵称", "昵称")
                if _normalize_sheet_text(row_map.get(field))
            )
        )
        for user_id in _query_registration_detection_user_ids_by_names(identity_values):
            candidate = _make_registration_detection_candidate(
                user_id,
                progress,
                evidence=["主数据姓名/昵称命中"],
                confidence="high",
            )
            if candidate is not None:
                candidates.append(candidate)
        for user_id, item in progress.items():
            labels = {_normalize_detection_label(label) for label in item.get("labels") or []}
            if labels.intersection(identity_labels):
                registration_group = _normalize_detection_label(row_map.get("分组"))
                candidate_groups = {
                    _normalize_detection_label(group)
                    for group in item.get("groups") or []
                    if _normalize_detection_label(group)
                }
                group_match = bool(registration_group and registration_group in candidate_groups)
                candidate = _make_registration_detection_candidate(
                    user_id,
                    progress,
                    evidence=["课程数据姓名/昵称命中", *(["课程数据分组命中"] if group_match else [])],
                    confidence="high" if group_match else "medium",
                )
                if candidate is not None:
                    candidates.append(candidate)
    return _merge_registration_detection_candidates(candidates)

