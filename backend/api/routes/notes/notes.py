from bisect import bisect_left
from math import ceil, isfinite

from backend.core.ai import chat as ai_chat
from backend.core.notes.queries import (
    _note_edge_ref_set,
    _serialize_note_list,
    get_note,
    list_notes,
)
from backend.core.notes.lingnet_diary import SOURCE_FIELD as LINGNET_DIARY_SOURCE_FIELD
from backend.core.notes.diary_management import (
    CODEX_DIARY_AI_RECORD_LIMIT_PER_BLOCK,
    CODEX_DIARY_ATTENDANCE_ABSOLUTE_TERMS,
    CODEX_DIARY_ATTENDANCE_FORCE_CONTEXT_TERMS,
    CODEX_DIARY_ATTENDANCE_FORCE_TERMS,
    CODEX_DIARY_AUTO_IMPORT_CRON,
    CODEX_DIARY_AUTO_IMPORT_TASK_NAME,
    CODEX_DIARY_BLOCK_FIELD,
    CODEX_DIARY_CATEGORY_CANDIDATE_LIMIT,
    CODEX_DIARY_CATEGORY_DESIGN_CONTEXT_TERMS,
    CODEX_DIARY_CATEGORY_DOMAIN_ALIASES,
    CODEX_DIARY_CATEGORY_HINT_STOPWORDS,
    CODEX_DIARY_CLASSIFICATION_BATCH_SIZE,
    CODEX_DIARY_CODEYUN_CLUSTER_ABSOLUTE_TERMS,
    CODEX_DIARY_CODEYUN_CLUSTER_FORCE_TERMS,
    CODEX_DIARY_CODEYUN_CLUSTER_OPERATION_TERMS,
    CODEX_DIARY_CODEYUN_GENERAL_ABSOLUTE_TERMS,
    CODEX_DIARY_CODEYUN_GENERAL_FORCE_TERMS,
    CODEX_DIARY_CODEYUN_GOVERNANCE_REQUEST_TERMS,
    CODEX_DIARY_CODEYUN_NOTE_FORCE_TERMS,
    CODEX_DIARY_DATE_FIELD,
    CODEX_DIARY_DIALOGUE_PREFIXES,
    CODEX_DIARY_DRAFT_BATCH_SIZE,
    CODEX_DIARY_ENGINEERING_VALUE_FORCE_TERMS,
    CODEX_DIARY_FANXIU_ABSOLUTE_TERMS,
    CODEX_DIARY_FANXIU_CONTEXT_FORCE_TERMS,
    CODEX_DIARY_FANXIU_FORCE_TERMS,
    CODEX_DIARY_FANXIU_JOB_MODEL_SUPPORT_TERMS,
    CODEX_DIARY_FANXIU_JOB_MODEL_TERMS,
    CODEX_DIARY_HEARTBEAT_INTERVAL_SECONDS,
    CODEX_DIARY_HTML_LI_NUMBER_PREFIX_RE,
    CODEX_DIARY_INPUT_METHOD_FORCE_TERMS,
    CODEX_DIARY_ITEM_NUMBER_PREFIX_RE,
    CODEX_DIARY_KNOWLEDGE_NOTE_ANSWER_TERMS,
    CODEX_DIARY_KNOWLEDGE_NOTE_REQUEST_TERMS,
    CODEX_DIARY_KNOWLEDGE_NOTE_TOPIC_TERMS,
    CODEX_DIARY_PROJECT_VALUE_FORCE_TERMS,
    CODEX_DIARY_PROMPT_VERSION,
    CODEX_DIARY_PYXLLIB_CODE_CHANGE_TERMS,
    CODEX_DIARY_PYXLLIB_CODE_PATH_MARKERS,
    CODEX_DIARY_RESULT_KEYWORDS,
    CODEX_DIARY_RUN_ID_FIELD,
    CODEX_DIARY_SCOPE_FIELD,
    CODEX_DIARY_SOURCE_THREADS_FIELD,
    CODEX_DIARY_STALE_HEARTBEAT_SECONDS,
    CODEX_DIARY_TARGET_SECONDS,
    CODEX_DIARY_TIMEOUT_SECONDS,
    CODEX_DIARY_TIMEZONE,
    CODEX_DIARY_TINY_TAIL_SECONDS,
    CODEX_DIARY_TITLE_BAD_VALUES,
    CODEX_DIARY_TITLE_KEYWORDS,
    CODEX_DIARY_TITLE_PARALLEL_RE,
    CODEX_DIARY_TOPIC_STOPWORDS,
    CODEX_DIARY_TOPIC_WEAK_SUBSTRINGS,
    CODEX_DIARY_WORKLOG_FIELD,
    CODEX_DIARY_ZAOHUA_CONTEXT_ANCHORS,
    CODEX_DIARY_ZAOHUA_CONTEXT_TERMS,
    CODEX_DIARY_ZAOHUA_FORCE_TERMS,
    CodexDiaryImportRunRead,
    CodexDiaryImportRunRequest,
    DiaryImportRunRequest,
    NOTE_AI_CATEGORY_DESCRIPTIONS,
    NOTE_AI_HTML_TAG_RE,
    NOTE_AI_WHITESPACE_RE,
    _CODEX_DIARY_LIST_ITEM_RE,
    _CODEX_DIARY_ORDERED_LIST_RE,
    _FANXIU_GENERIC_JOB_LABELS,
    _absorb_tiny_codex_diary_blocks,
    _add_codex_diary_category_score,
    _annotate_codex_diary_record_category,
    _annotate_codex_diary_segment_topic,
    _append_record_to_codex_diary_message_segment,
    _apply_codex_diary_progress_base_minutes,
    _build_codex_diary_ai_system_prompt,
    _build_codex_diary_ai_user_prompt,
    _build_codex_diary_block_key,
    _build_codex_diary_blocks,
    _build_codex_diary_blocks_result,
    _build_codex_diary_body_html,
    _build_codex_diary_category_lookup,
    _build_codex_diary_category_scores,
    _build_codex_diary_classification_system_prompt,
    _build_codex_diary_classification_user_prompt,
    _build_codex_diary_completion_progress_expr,
    _build_codex_diary_duplicate_http_error,
    _build_codex_diary_entry_title,
    _build_codex_diary_message_segments,
    _build_codex_diary_note_title_hints,
    _build_codex_diary_record_category_candidates,
    _build_codex_diary_record_fallback_group_key,
    _build_codex_diary_record_summary,
    _build_codex_diary_scope_identity,
    _build_codex_diary_segment_topic_signature,
    _build_codex_diary_source_result,
    _build_codex_diary_summary_entries,
    _build_codex_diary_title,
    _build_codex_diary_topic_groups,
    _build_codex_diary_topic_signature,
    _build_codex_diary_worklog,
    _build_note_type_palette_response,
    _can_merge_codex_diary_segment_into_current,
    _choose_primary_codex_diary_title_clause,
    _classify_codex_diary_records_with_ai,
    _clean_codex_diary_classification_text,
    _clean_codex_diary_summary_text,
    _codex_diary_category_description,
    _codex_diary_category_item_by_key,
    _codex_diary_category_labels_for_weights,
    _codex_diary_category_result,
    _codex_diary_default_category_key,
    _codex_diary_domain_aliases_for_palette_item,
    _codex_diary_duration_minutes,
    _codex_diary_entry_label,
    _codex_diary_note_duration_seconds,
    _codex_diary_note_start_at,
    _codex_diary_preserve_source_footer,
    _codex_diary_public_note_ids,
    _codex_diary_public_note_numeric_ids,
    _codex_diary_queue_has_active_task,
    _codex_diary_record_primary_score,
    _codex_diary_turn_duration_seconds,
    _codex_diary_yesterday_text,
    _collect_codex_diary_source,
    _collect_note_type_usage,
    _collect_note_type_usage_sqlite,
    _collect_project_palette_candidates,
    _count_codex_diary_term_hits,
    _create_codex_diary_import_run_record,
    _create_codex_diary_note,
    _default_note_type_palette_items,
    _discover_legacy_color_palette_items,
    _discover_used_note_type_items,
    _draft_codex_diary_blocks_in_batches,
    _draft_codex_diary_blocks_once,
    _draft_codex_diary_blocks_with_ai,
    _enforce_codex_diary_primary_category,
    _extract_codex_diary_ai_json,
    _extract_codex_diary_category_hint_tokens,
    _extract_codex_diary_list_items,
    _extract_codex_diary_topic_tokens,
    _fallback_note_ai_default_category_item,
    _fanxiu_registered_job_identity_terms,
    _find_active_codex_diary_category_note_ids,
    _find_codex_diary_category_key_by_domain_marker,
    _find_existing_codex_diary_notes,
    _format_codex_diary_inline_html,
    _format_codex_diary_time,
    _get_accessible_note_by_any_ref,
    _get_codex_diary_entries,
    _get_custom_field_value,
    _has_codex_diary_pyxllib_code_change_evidence,
    _inherit_codex_diary_thread_domain_categories,
    _is_codex_diary_ai_palette_item,
    _is_codex_diary_dialogue_sentence,
    _is_codex_diary_hidden_ai_category_item,
    _is_codex_diary_low_information_title,
    _is_codex_diary_synthetic_turn,
    _is_high_signal_codex_diary_topic_token,
    _is_imported_script_category_key,
    _is_specific_codex_diary_category_key,
    _iter_unique_codex_diary_palette_items,
    _join_codex_diary_summary_sentences,
    _load_note_type_palette_items,
    _mark_codex_diary_import_run_failed,
    _merge_codex_diary_blocks_for_target_duration,
    _new_codex_diary_message_segment,
    _normalize_codex_diary_ai_summary_items,
    _normalize_codex_diary_ai_title,
    _normalize_codex_diary_category_weights,
    _normalize_codex_diary_compare_text,
    _normalize_codex_diary_day_progress,
    _normalize_note_type_palette_item,
    _normalize_note_type_palette_items,
    _normalize_project_palette_token,
    _parse_codex_diary_date,
    _reaggregate_codex_diary_category_notes,
    _record_created_note_metadata_feedback_safely,
    _repair_codex_diary_body_number_prefixes,
    _repair_diary_presentation,
    _replace_custom_field_values,
    _resolve_codex_diary_category,
    _resolve_codex_diary_group_categories,
    _resolve_codex_diary_weighted_categories,
    _resolve_effective_note_categories_payload,
    _resolve_effective_note_types_payload,
    _resolve_note_legacy_id,
    run_diary_import as _run_codex_diary_import_worker,
    _score_codex_diary_category_texts,
    _score_codex_diary_summary_sentence,
    _score_codex_diary_topic_group,
    _select_best_codex_diary_category_key,
    _select_codex_diary_topic_group,
    _serialize_codex_diary_import_run,
    _serialize_codex_diary_import_run_summary,
    _should_start_new_codex_diary_message_segment,
    _snapshot_codex_diary_entries,
    _soft_delete_codex_diary_notes,
    _split_codex_diary_summary_sentences,
    _strip_codex_diary_item_number_prefix,
    _strip_codex_diary_title_noise,
    _touch_codex_diary_run,
    _truncate_codex_diary_text,
    _write_lingnet_diary_blocks,
    aggregate_lingnet_diary_fragments,
    cancel_codex_diary_import_run,
    get_codex_diary_auto_import_status,
    mark_stale_codex_diary_import_runs,
    maybe_enqueue_codex_diary_yesterday_import,
    normalize_diary_durations,
    normalize_lingnet_diary_labels,
    rebuild_lingnet_diary_day,
    restore_codex_diary_run_metadata,
    run_codex_diary_auto_import_job,
    submit_diary_import,
)
from backend.core.notes.management import (
    NOTE_SAVE_ATTEMPTS,
    _broadcast_note_resource_update,
    _get_accessible_note,
    _is_numeric_note_ref,
    _note_public_id,
    _note_resource_update_room,
    save_note,
)
from backend.core.notes.mutations import (
    stage_note_update,
    NOTE_HISTORY_FIELD_MAP,
    NOTE_HISTORY_NON_MERGEABLE_FIELDS,
    _active_note_condition,
    append_note_history as _append_note_history,
    _apply_completion_progress_expr_to_note_data,
    _build_legacy_fields_from_taxonomy,
    _build_note_taxonomy_fields,
    _merge_existing_progress_into_custom_fields,
    prepare_note_update as _prepare_note_update_data,
    record_note_feedback as _record_note_metadata_feedback_safely,
    serialize_note_read as _serialize_note_read,
    build_note_node,
    claim_note_version
)
import html
import hashlib
import json
import threading
import anyio
from functools import lru_cache
from typing import Any, Callable, Iterable, List, Optional, Tuple, Literal
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, delete, select, func, or_
from sqlalchemy import text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import load_only
from sqlalchemy.orm.attributes import flag_modified
from backend.db import get_session
from backend.core.notes.merge import NoteMergeRequest, merge_notes, merge_metadata
from backend.models import (
    AppSetting,
    CodexDiaryImportRun,
    NoteMetadataFeedbackOptimizationRun,
    NoteNode,
    NoteEdge,
    ResourceAccessGrant,
    User,
    UserDevice,
)
from backend.schemas import (
    NoteCreate,
    NoteRead,
    NoteUpdate,
    NoteCategoryPaletteResponse,
    NoteCategoryMergeRequest,
    NoteCategoryPaletteUpdateRequest,
    EdgeCreate,
    EdgeRead,
    NoteListRead,
    GraphData,
    NoteFilterRule,
    NoteQueryRequest,
    NoteQueryResponse,
    NoteProgramRequest,
    NoteProgramResponse,
    NoteCalendarSummaryRequest,
    NoteCalendarSummaryResponse,
    NoteBatchUpdateRequest,
    NoteBatchUpdateResponse,
    AiNoteCategorizeRequest,
    AiNoteCategorizeResponse,
)
from backend.core.ai.chat import (
    LEGACY_DEEPSEEK_PROVIDER_IDS,
    OllamaClientError,
    chat_with_provider,
)
from backend.core.ai.app_config import (
    AI_APP_CODEX_DIARY,
    AI_APP_NOTE_TAXONOMY,
    AiAppConfigError,
    resolve_ai_app_runtime_config,
)
from backend.core.jobs.executor import background_task_queue
from backend.core.jobs.local_runtime import find_active_local_job_run, submit_local_job
from backend.core.ai.chat_user_config import (
    AiChatUserConfigError,
    list_user_ai_chat_custom_provider_configs,
)
from backend.core.access.auth import get_current_active_user
from backend.core.codex.sessions import (
    resolve_codex_daily_summary_epoch_range,
)
from backend.core.codex.weekly_quota import list_codex_weekly_quota_snapshots
from backend.core.devices.codex_summary import collect_multi_codex_daily_summary_source
from backend.core.access.feature_access_guard import require_feature_access_dependency
from backend.core.notes.diary_summary import batch_diary_records, format_diary_duration
from backend.core.notes.guest import get_current_active_or_guest_notes_user
from backend.core.notes.access import note_list_mapping_to_response_dict, note_to_list_response_dict, note_to_response_dict
from backend.core.notes.semantics import (
    NOTE_CATEGORY_BUILTIN_KEYS,
    NOTE_CATEGORY_DEFAULT,
    NOTE_CATEGORY_UNCATEGORIZED,
    NOTE_FORM_DEFAULT,
    NOTE_FORM_DOCUMENT,
    NOTE_FORM_MEMO,
    NOTE_KIND_DEFAULT,
    NOTE_SCENE_DEFAULT,
    NOTE_TYPE_BUILTIN_PALETTE,
    NOTE_TYPE_DEFAULT,
    build_legacy_color_type_key,
    build_note_category_palette_setting_key,
    build_note_type_palette_setting_key,
    derive_legacy_semantics_from_taxonomy,
    derive_note_taxonomy_from_legacy,
    derive_primary_category,
    derive_primary_node_type,
    get_legacy_color_from_type_key,
    is_legacy_color_type_key,
    is_note_auto_classification_blocked_category,
    merge_note_types,
    normalize_note_categories,
    normalize_note_color,
    normalize_note_form,
    normalize_note_scene,
    normalize_note_types,
)
from backend.core.notes.progress import (
    get_completion_progress_expr,
    PROGRESS_QUERY_FIELDS,
    get_note_progress_query_value,
    is_note_system_custom_field_key,
    normalize_completion_progress_expr,
    set_completion_progress_expr,
)
from backend.core.notes.metadata_feedback import (
    create_note_metadata_feedback_optimization_run,
    get_note_metadata_feedback_status,
    record_codex_maintenance_feedback,
    record_note_metadata_feedback_for_created_note,
    record_note_metadata_feedback_for_update,
    serialize_note_metadata_feedback_optimization_run,
)
from backend.core.notes.refs import (
    build_note_ref_map,
    load_notes_by_refs,
    note_edge_ref,
    note_public_api_id,
    note_public_id,
    note_ref_aliases,
)
from backend.core.notes.walker import NoteGraphContext, NoteWalker, _resolve_time_point_expr
from backend.core.notes.identity import allocate_new_note_identity
from backend.core.resources.identity import RESOURCE_TYPE_NOTE
from backend.core.notes.document_formats import validate_note_body
from backend.core.resources.optimistic_mutation import changed_fields_from_request, stale_field_conflicts
from backend.core.runtime.websocket_connections import manager as ws_manager
import time
import uuid

router = APIRouter(
    dependencies=[Depends(require_feature_access_dependency("note-tools"))],
)

ALLOWED_ORDER_FIELDS = {"updated_at", "created_at", "start_at", "weight", "title", "private_level"}
NOTE_LIST_LOAD_COLUMNS = (
    NoteNode.id,
    NoteNode.numeric_id,
    NoteNode.legacy_id,
    NoteNode.user_id,
    NoteNode.title,
    NoteNode.format_type,
    NoteNode.weight,
    NoteNode.node_type,
    NoteNode.note_types,
    NoteNode.note_categories,
    NoteNode.primary_category,
    NoteNode.note_form,
    NoteNode.note_kind,
    NoteNode.note_scene,
    NoteNode.color,
    NoteNode.weight_mode,
    NoteNode.private_level,
    NoteNode.custom_fields,
    NoteNode.created_at,
    NoteNode.updated_at,
    NoteNode.start_at,
    NoteNode.deleted_at,
    NoteNode.deleted_by_user_id,
)
NOTE_LIST_LOAD_FIELD_NAMES = {column.key for column in NOTE_LIST_LOAD_COLUMNS}
NOTE_CALENDAR_SCORE_COLUMNS = (
    NoteNode.id,
    NoteNode.numeric_id,
    NoteNode.weight,
    NoteNode.start_at,
)
NOTE_AI_APP_ID = "note-taxonomy"
NOTE_AI_FORM_OPTIONS = (
    {"key": "note", "label": "笔记", "description": "普通笔记形态"},
    {"key": "document", "label": "文档", "description": "偏正文排版的文档形态"},
    {"key": "memo", "label": "备忘", "description": "更短平快的便签形态"},
    {"key": "music", "label": "音乐", "description": "音乐作品、专辑或音频素材"},
    {"key": "video", "label": "影视", "description": "电影、剧集、视频或影像资料"},
    {"key": "game", "label": "游戏", "description": "游戏作品、攻略记录或游玩资料"},
    {"key": "book", "label": "书籍", "description": "书籍、电子书或长篇阅读材料"},
)
NOTE_AI_REFERENCE_SAMPLE_LIMIT = 40
NOTE_AI_REFERENCE_PER_COMBO_LIMIT = 4
NOTE_AI_HTML_BREAK_RE = re.compile(r"</?(?:p|div|li|tr|h[1-6]|blockquote)\b[^>]*>|<br\s*/?>", re.IGNORECASE)
NOTE_AI_TITLE_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+", re.IGNORECASE)
CALENDAR_YEAR_MONTH_MEMOS_SETTING_VERSION = 1
CALENDAR_YEAR_MONTH_MEMO_KEY_RE = re.compile(r"^\d{4}-\d{2}$")
CALENDAR_YEAR_TITLE_KEY_RE = re.compile(r"^\d{4}$")
CODEX_DIARY_PROGRESS_BASE_MINUTES = CODEX_DIARY_TARGET_SECONDS // 60


class CalendarYearMonthMemosRead(BaseModel):
    memos: dict[str, str] = Field(default_factory=dict)
    year_titles: dict[str, str] = Field(default_factory=dict)
    updated_at: Optional[float] = None


class CalendarYearMonthMemosUpdate(BaseModel):
    memos: Optional[dict[str, str]] = None
    year_titles: Optional[dict[str, str]] = None


NOTE_DOC_RESOURCE_TYPE = RESOURCE_TYPE_NOTE

NOTE_AI_TITLE_DOMAIN_FORCE_TERMS = (
    (
        ("造化仙缘", "zaohua", "godworld"),
        (
            "造化仙缘",
            "GodWorld",
            "天道插件",
            "天道试炼",
            "code4101.zaohua",
        ),
    ),
    (
        ("凡修", "fanxiu"),
        (
            "凡修",
            "fanxiu",
            "动态插桩",
            "论道",
            "镇邪",
            "宗门镇邪",
            "日常镇邪",
            "日常_vip",
            "daily_vip",
            "洞天福地",
            "魔祖",
            "宗门灵泉",
            "作业状态设计",
            "作业执行模型",
            "run_status",
            "job_status",
            "兑换码缓存",
            "兑换礼包码",
            "每周_礼包码",
            "gift_code_redeem",
        ),
    ),
    (
        ("考勤", "attendance", "kq"),
        (
            "考勤",
            "考勤调度",
            "问卷星",
            "返款",
            "clockin",
        ),
    ),
)


class NoteMetadataFeedbackOptimizationRunRequest(BaseModel):
    trigger_reason: str = "manual"


def _filter_note_auto_classification_category_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        key = str(item.get("key") or "").strip()
        label = str(item.get("label") or "").strip()
        if not key or key in seen or is_note_auto_classification_blocked_category(key, label):
            continue
        seen.add(key)
        filtered.append(item)

    if NOTE_CATEGORY_DEFAULT not in seen:
        default_item = _fallback_note_ai_default_category_item()
        filtered.insert(0, default_item)
    return filtered


def _resolve_effective_note_types(note: NoteNode) -> list[dict[str, Any]]:
    return _resolve_effective_note_types_payload(note.note_types, note.node_type, note.color)


def _find_in_use_note_type_keys(user_id: int, target_keys: set[str], session: Session) -> set[str]:
    if not target_keys:
        return set()

    unresolved = {key for key in target_keys if key}
    if not unresolved:
        return set()

    matched: set[str] = set()
    rows = session.exec(
        select(
            NoteNode.note_categories,
            NoteNode.primary_category,
            NoteNode.note_types,
            NoteNode.node_type,
            NoteNode.note_kind,
            NoteNode.color,
        ).where(NoteNode.user_id == user_id)
    ).all()
    for note_categories, primary_category, note_types, node_type, note_kind, color in rows:
        for item in _resolve_effective_note_categories_payload(
            note_categories,
            primary_category,
            note_types,
            node_type,
            note_kind,
            color,
        ):
            key = str(item.get("key") or "").strip()
            if key in unresolved:
                matched.add(key)
                unresolved.discard(key)
                if not unresolved:
                    return matched
    return matched


def _is_note_type_in_use(user_id: int, type_key: str, session: Session) -> bool:
    normalized_key = str(type_key or "").strip()
    if not normalized_key:
        return False
    return normalized_key in _find_in_use_note_type_keys(user_id, {normalized_key}, session)


def _ensure_note_type_labels_unique(items: list[dict[str, Any]]) -> None:
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for item in items:
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        normalized = label.casefold()
        previous = seen.get(normalized)
        if previous is not None:
            duplicates.append(label)
            continue
        seen[normalized] = label
    if duplicates:
        duplicate_labels = ", ".join(sorted(set(duplicates)))
        raise HTTPException(status_code=400, detail=f"Category labels must be unique: {duplicate_labels}")


def _get_note_type_palette_keys(user_id: int, session: Session) -> set[str]:
    response = _build_note_type_palette_response(user_id, session)
    return {
        str(item.get("key") or "").strip()
        for item in response.get("items", [])
        if str(item.get("key") or "").strip()
    }


def _serialize_note_edge(
    edge: NoteEdge,
    *,
    note_public_ids: dict[str, int | str] | None = None,
    session: Session | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    public_ids = note_public_ids or {}

    def resolve(note_id: str) -> int | str:
        normalized = str(note_id or "")
        if normalized in public_ids:
            return public_ids[normalized]
        if session is not None:
            ref_conditions = [
                NoteNode.id == normalized,
                NoteNode.legacy_id == normalized,
            ]
            if normalized.isdecimal():
                ref_conditions.append(NoteNode.numeric_id == int(normalized))
            query = select(NoteNode).where(or_(*ref_conditions))
            if user_id is not None:
                query = query.where(NoteNode.user_id == user_id)
            note = session.exec(query).first()
            if note is not None:
                return note_public_api_id(note)
        return normalized

    return {
        "id": str(edge.id),
        "user_id": int(edge.user_id),
        "source_id": resolve(edge.source_id),
        "target_id": resolve(edge.target_id),
        "label": edge.label,
        "created_at": float(edge.created_at or 0),
    }


def _serialize_note_edges_for_nodes(edges: list[NoteEdge], notes: list[NoteNode]) -> list[dict[str, Any]]:
    note_public_ids: dict[str, int | str] = {}
    for note in notes:
        public_id = note_public_api_id(note)
        for ref in note_ref_aliases(note):
            note_public_ids[ref] = public_id
    return [_serialize_note_edge(edge, note_public_ids=note_public_ids) for edge in edges]


def _note_mapping_public_api_id(note: Any) -> int | str:
    numeric_id = int(note.get("numeric_id") or 0)
    if numeric_id > 0:
        return numeric_id
    return str(note.get("id") or "")


def _note_mapping_ref_aliases(note: Any) -> set[str]:
    refs = {
        str(note.get("id") or "").strip(),
        str(note.get("legacy_id") or "").strip(),
        str(_note_mapping_public_api_id(note)).strip(),
    }
    return {ref for ref in refs if ref}


def _note_mapping_edge_ref_set(notes: Iterable[Any]) -> set[str]:
    refs: set[str] = set()
    for note in notes:
        refs.update(_note_mapping_ref_aliases(note))
    return refs


def _serialize_note_edges_for_note_mappings(edges: list[NoteEdge], notes: Iterable[Any]) -> list[dict[str, Any]]:
    note_public_ids: dict[str, int | str] = {}
    for note in notes:
        public_id = _note_mapping_public_api_id(note)
        for ref in _note_mapping_ref_aliases(note):
            note_public_ids[ref] = public_id
    return [_serialize_note_edge(edge, note_public_ids=note_public_ids) for edge in edges]


def _maybe_strip_note_list_custom_fields(
    nodes: list[dict[str, Any]],
    *,
    include_custom_fields: bool,
) -> list[dict[str, Any]]:
    if include_custom_fields:
        return nodes
    return [{key: value for key, value in node.items() if key != "custom_fields"} for node in nodes]


def _serialize_note_program_nodes(
    nodes: list[dict[str, Any]],
    *,
    include_custom_fields: bool,
) -> list[dict[str, Any]]:
    return _maybe_strip_note_list_custom_fields(nodes, include_custom_fields=include_custom_fields)


def _load_edges_between_refs(session: Session, user_id: int, refs: set[str]) -> list[NoteEdge]:
    if not refs:
        return []
    candidate_edges = session.exec(
        select(NoteEdge).where(
            NoteEdge.user_id == user_id,
            NoteEdge.source_id.in_(refs),
        )
    ).all()
    return [edge for edge in candidate_edges if edge.target_id in refs]


def _html_to_plain_text(value: Any) -> str:
    text = str(value or "")
    if not text.strip():
        return ""
    text = NOTE_AI_HTML_BREAK_RE.sub("\n", text)
    text = NOTE_AI_HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ")
    return NOTE_AI_WHITESPACE_RE.sub(" ", text).strip()


def _truncate_note_ai_text(value: str, limit: int = 4000) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}..."


def _extract_note_ai_json(raw_content: Any) -> dict[str, Any]:
    content = str(raw_content or "").strip()
    if not content:
        raise HTTPException(status_code=502, detail="AI 没有返回可解析的 JSON")

    if content.startswith("```"):
        fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
        if fence_match:
            content = fence_match.group(1).strip()

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\})", content, re.DOTALL)
        if not match:
            raise HTTPException(status_code=502, detail="AI 没有返回可解析的 JSON")
        try:
            parsed = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="AI 返回的 JSON 格式无效") from exc

    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="AI 返回的结果不是 JSON 对象")
    return parsed


def _resolve_note_ai_runtime_config(
    payload: AiNoteCategorizeRequest,
    *,
    current_user: User,
    session: Session,
) -> tuple[str, str | None, str | None, str | None]:
    try:
        runtime = resolve_ai_app_runtime_config(
            session=session,
            current_user=current_user,
            app_id=AI_APP_NOTE_TAXONOMY,
            provider=payload.provider,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model=payload.model,
        )
    except AiAppConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return str(runtime["provider"]), runtime["base_url"], runtime["api_key"], runtime["model"]


def _normalize_note_ai_choice(
    value: Any,
    *,
    field_label: str,
    allowed_keys: set[str],
) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise HTTPException(status_code=502, detail=f"AI 没有返回 {field_label}")
    if normalized not in allowed_keys:
        raise HTTPException(status_code=502, detail=f"AI 返回了未知{field_label}：{normalized}")
    return normalized


def _normalize_note_ai_title(value: Any, limit: int = 120) -> str:
    normalized = NOTE_AI_WHITESPACE_RE.sub(" ", str(value or "")).strip()
    if len(normalized) > limit:
        normalized = normalized[: max(1, limit - 1)].rstrip() + "…"
    return normalized


def _build_note_ai_title_tokens(title: str) -> set[str]:
    normalized = str(title or "").casefold()
    tokens: set[str] = set()
    for part in NOTE_AI_TITLE_TOKEN_RE.findall(normalized):
        if re.fullmatch(r"[a-z0-9]+", part):
            tokens.add(part)
            continue
        if len(part) <= 4:
            tokens.add(part)
        tokens.update(char for char in part if char.strip())
        tokens.update(part[index:index + 2] for index in range(len(part) - 1))
    return {token for token in tokens if token}


def _resolve_note_ai_taxonomy_snapshot(
    *,
    note_categories: Any,
    primary_category: Any,
    note_form: Any,
    note_scene: Any,
    note_types: Any,
    node_type: Any,
    note_kind: Any,
    color: Any,
) -> dict[str, str]:
    has_explicit_taxonomy = bool(note_categories or primary_category or note_form or note_scene)
    if has_explicit_taxonomy:
        fallback_category = str(primary_category or NOTE_CATEGORY_DEFAULT).strip() or NOTE_CATEGORY_DEFAULT
        normalized_categories = normalize_note_categories(note_categories, fallback_category=fallback_category)
        return {
            "primary_category": derive_primary_category(normalized_categories, fallback_category),
            "note_form": normalize_note_form(note_form, default=NOTE_FORM_DEFAULT),
            "note_scene": normalize_note_scene(note_scene or note_kind, default=NOTE_SCENE_DEFAULT),
        }

    legacy_taxonomy = derive_note_taxonomy_from_legacy(
        _resolve_effective_note_types_payload(note_types, node_type, color),
        node_type=str(node_type or NOTE_TYPE_DEFAULT).strip() or NOTE_TYPE_DEFAULT,
        note_kind=str(note_kind or NOTE_KIND_DEFAULT).strip() or NOTE_KIND_DEFAULT,
    )
    return {
        "primary_category": str(legacy_taxonomy["primary_category"]),
        "note_form": str(legacy_taxonomy["note_form"]),
        "note_scene": str(legacy_taxonomy["note_scene"]),
    }


def _score_note_ai_reference_title(current_title: str, current_tokens: set[str], candidate_title: str) -> int:
    if not current_title or not candidate_title:
        return 0

    score = 0
    if candidate_title == current_title:
        score += 1000
    elif candidate_title in current_title or current_title in candidate_title:
        score += 200

    candidate_tokens = _build_note_ai_title_tokens(candidate_title)
    if current_tokens and candidate_tokens:
        shared = len(current_tokens & candidate_tokens)
        score += shared * 20
        if shared:
            score += int((shared / max(len(current_tokens), len(candidate_tokens))) * 100)

    return score


def _collect_note_ai_reference_lines(
    note: NoteNode,
    *,
    palette_items: list[dict[str, Any]],
    session: Session,
    limit: int = NOTE_AI_REFERENCE_SAMPLE_LIMIT,
) -> list[str]:
    form_labels = {item["key"]: item["label"] for item in NOTE_AI_FORM_OPTIONS}
    category_labels = {
        str(item.get("key") or "").strip(): str(item.get("label") or "").strip() or str(item.get("key") or "").strip()
        for item in palette_items
        if str(item.get("key") or "").strip()
    }
    current_title = _normalize_note_ai_title(note.title, limit=200).casefold()
    current_tokens = _build_note_ai_title_tokens(current_title)
    rows = session.exec(
        select(
            NoteNode.id,
            NoteNode.title,
            NoteNode.note_categories,
            NoteNode.primary_category,
            NoteNode.note_form,
            NoteNode.note_scene,
            NoteNode.note_types,
            NoteNode.node_type,
            NoteNode.note_kind,
            NoteNode.color,
            NoteNode.updated_at,
        ).where(
            NoteNode.user_id == note.user_id,
            NoteNode.id != note.id,
            NoteNode.title.is_not(None),
        )
    ).all()

    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    seen_lines: set[str] = set()
    for (
        _candidate_id,
        raw_title,
        note_categories,
        primary_category_value,
        note_form_value,
        note_scene_value,
        note_types,
        node_type,
        note_kind,
        color,
        updated_at,
    ) in rows:
        title = _normalize_note_ai_title(raw_title)
        if not title:
            continue

        taxonomy = _resolve_note_ai_taxonomy_snapshot(
            note_categories=note_categories,
            primary_category=primary_category_value,
            note_form=note_form_value,
            note_scene=note_scene_value,
            note_types=note_types,
            node_type=node_type,
            note_kind=note_kind,
            color=color,
        )
        primary_category = taxonomy["primary_category"]
        note_form = taxonomy["note_form"]
        if primary_category not in category_labels:
            continue
        combo_key = (primary_category, note_form)
        line = (
            f"- {title} | {primary_category}({category_labels.get(primary_category, primary_category)})"
            f" | {note_form}({form_labels.get(note_form, note_form)})"
        )
        if line in seen_lines:
            continue
        seen_lines.add(line)
        buckets.setdefault(combo_key, []).append({
            "score": _score_note_ai_reference_title(current_title, current_tokens, title.casefold()),
            "updated_at": float(updated_at or 0),
            "title": title.casefold(),
            "line": line,
        })

    bucket_entries: list[dict[str, Any]] = []
    for combo_key, items in buckets.items():
        items.sort(key=lambda item: (-int(item["score"]), -float(item["updated_at"]), str(item["title"])))
        bucket_entries.append({
            "combo_key": combo_key,
            "items": items[:NOTE_AI_REFERENCE_PER_COMBO_LIMIT],
            "best_score": int(items[0]["score"]) if items else 0,
            "best_updated_at": float(items[0]["updated_at"]) if items else 0,
        })

    bucket_entries.sort(
        key=lambda bucket: (
            -int(bucket["best_score"]),
            str(bucket["combo_key"][0]),
            str(bucket["combo_key"][1]),
            -float(bucket["best_updated_at"]),
        )
    )
    selected: list[str] = []
    for sample_index in range(NOTE_AI_REFERENCE_PER_COMBO_LIMIT):
        for bucket in bucket_entries:
            items = bucket["items"]
            if sample_index >= len(items):
                continue
            if len(selected) >= limit:
                return selected
            selected.append(str(items[sample_index]["line"]))
    return selected


def _resolve_note_ai_forced_title_category(
    title: Any,
    *,
    palette_items: list[dict[str, Any]],
) -> tuple[str | None, list[str]]:
    normalized_title = _normalize_project_palette_token(_normalize_note_ai_title(title, limit=200))
    if not normalized_title:
        return None, []

    palette_lookup: dict[str, dict[str, Any]] = {}
    for item in palette_items:
        for value in (
            item.get("key"),
            item.get("label"),
            str(item.get("key") or "").removeprefix("custom_"),
        ):
            token = _normalize_project_palette_token(value)
            if token and token not in palette_lookup:
                palette_lookup[token] = item

    matches: dict[str, list[str]] = {}
    for domain_markers, terms in NOTE_AI_TITLE_DOMAIN_FORCE_TERMS:
        category_key = _find_codex_diary_category_key_by_domain_marker(palette_lookup, domain_markers)
        if not category_key:
            continue
        matched_terms = [
            term
            for term in terms
            if _normalize_project_palette_token(term) in normalized_title
        ]
        if matched_terms:
            matches.setdefault(category_key, []).extend(matched_terms)

    fanxiu_category_key = _find_codex_diary_category_key_by_domain_marker(
        palette_lookup,
        ("凡修", "fanxiu"),
    )
    if fanxiu_category_key:
        matched_job_terms = [
            term
            for term in _fanxiu_registered_job_identity_terms()
            if _normalize_project_palette_token(term) in normalized_title
        ]
        if matched_job_terms:
            matches.setdefault(fanxiu_category_key, []).extend(matched_job_terms)

    if len(matches) != 1:
        return None, []
    category_key, matched_terms = next(iter(matches.items()))
    return category_key, list(dict.fromkeys(matched_terms))


def _build_note_ai_prompt(
    note: NoteNode,
    *,
    palette_items: list[dict[str, Any]],
    session: Session,
) -> tuple[str, str]:
    def _format_category_line(item: dict[str, Any]) -> str:
        key = str(item.get("key") or "").strip()
        label = str(item.get("label") or "").strip() or key
        description = str(item.get("description") or "").strip() or NOTE_AI_CATEGORY_DESCRIPTIONS.get(key, "").strip()
        if description:
            return f"- {key} | {label} | {description}"
        return f"- {key} | {label}"

    categories_text = "\n".join(
        _format_category_line(item)
        for item in palette_items
        if str(item.get("key") or "").strip()
    )
    forms_text = "\n".join(
        f"- {item['key']} | {item['label']} | {item['description']}"
        for item in NOTE_AI_FORM_OPTIONS
    )
    plain_title = _normalize_note_ai_title(note.title, limit=200)
    if not plain_title:
        raise HTTPException(status_code=400, detail="当前节点缺少可供分析的标题")

    reference_text = "\n".join(_collect_note_ai_reference_lines(note, palette_items=palette_items, session=session))
    if not reference_text:
        reference_text = "(无可用参考样本)"
    forced_category_key, matched_domain_terms = _resolve_note_ai_forced_title_category(
        plain_title,
        palette_items=palette_items,
    )
    category_label_map = {
        str(item.get("key") or "").strip(): str(item.get("label") or "").strip()
        for item in palette_items
        if str(item.get("key") or "").strip()
    }
    domain_hint_text = (
        f"命中领域专有词：{'、'.join(matched_domain_terms)}；"
        f"应归入 {forced_category_key}({category_label_map.get(forced_category_key, forced_category_key)})。"
        if forced_category_key
        else "(未命中唯一的高置信领域专有词)"
    )

    system_prompt = (
        "你是 CodeYun 星图笔记里的“笔记分类”应用。"
        "你的任务是仅根据当前节点标题，并参考其他已有条目的标题、分类和形态，"
        "为单条笔记选择最合适的分类和形态。"
        "正文不会提供，也不要尝试根据正文推断。"
        "必须严格从候选项中各选 1 个，不得自造值。"
        "优先根据标题语义和已有标注习惯判断分类，根据标题体现的内容载体判断形态。"
        "分类先判断实际业务对象，再判断实现工具：游戏任务名、课程业务名等领域专有词优先于仓库名、Python 库名和通用技术词。"
        "pyxllib 只有在标题直接表达 pyxllib 通用库本身的设计、实现、修复或讲解，且没有考勤、凡修等更具体业务对象时才可选择；它作为依赖、归档位置或实现工具时不能决定分类。"
        "如果标题领域提示命中唯一的高置信分类，primary_category 必须采用该提示。"
        f"信息不足时，优先使用保守默认值：primary_category={NOTE_CATEGORY_DEFAULT}，note_form={NOTE_FORM_DEFAULT}。"
        "只返回 JSON 对象，不要 Markdown，不要额外解释。"
    )
    user_prompt = (
        "可用分类:\n"
        f"{categories_text}\n\n"
        "可用形态:\n"
        f"{forms_text}\n\n"
        "节点标题:\n"
        f"{plain_title or '(空)'}\n\n"
        "标题领域提示:\n"
        f"{domain_hint_text}\n\n"
        "已有条目标注样本（仅标题和元数据，格式：标题 | 分类 | 形态）:\n"
        f"{reference_text}\n\n"
        "请优先参考与当前标题更接近的样本，但不要机械照抄；如果信息不足，就回退到默认值。\n"
        "请输出严格 JSON，格式如下:\n"
        '{"primary_category":"分类key","note_form":"形态key","reason":"一句话说明","confidence":0.0}'
    )
    return system_prompt, user_prompt


def _deleted_note_condition():
    return NoteNode.deleted_at > 0


def _resolve_note_public_ref(note_ref: str, current_user: User, session: Session) -> str | None:
    note = _get_accessible_note(note_ref, current_user, session)
    if note is None:
        return None
    return _note_public_id(note)


def _get_filtered_edge_pool(
    seed_note_id: str,
    mode: str,
    user_id: int,
    session: Session
) -> List[NoteEdge]:
    edges = session.exec(select(NoteEdge).where(NoteEdge.user_id == user_id)).all()
    if mode == "satellite":
        seed_refs = {str(seed_note_id)}
        edges = [edge for edge in edges if str(edge.target_id) not in seed_refs]
    return edges


def _get_component_note_ids(
    seed_note_id: str,
    mode: str,
    user_id: int,
    session: Session
) -> Tuple[set[str], List[NoteEdge]]:
    normalized_seed_id = str(seed_note_id or "").strip()
    if not _is_numeric_note_ref(normalized_seed_id):
        raise HTTPException(status_code=404, detail="Note not found")
    start_note = session.exec(
        select(NoteNode)
        .where(NoteNode.numeric_id == int(normalized_seed_id), NoteNode.user_id == user_id)
        .where(_active_note_condition())
    ).first()
    if not start_note:
        raise HTTPException(status_code=404, detail="Note not found")

    seed_node_id = _note_public_id(start_note)
    all_notes = session.exec(
        select(NoteNode).where(NoteNode.user_id == user_id).where(_active_note_condition())
    ).all()
    ref_to_note = build_note_ref_map(all_notes)
    edges = session.exec(select(NoteEdge).where(NoteEdge.user_id == user_id)).all()
    adj: dict[str, list[str]] = {}
    component_edges: list[NoteEdge] = []
    for edge in edges:
        source_note = ref_to_note.get(str(edge.source_id))
        target_note = ref_to_note.get(str(edge.target_id))
        if source_note is None or target_note is None:
            continue
        u, v = _note_public_id(source_note), _note_public_id(target_note)
        if mode == "satellite" and v == seed_node_id:
            continue
        component_edges.append(edge)
        adj.setdefault(u, []).append(v)
        adj.setdefault(v, []).append(u)

    visited = {seed_node_id}
    queue = [seed_node_id]
    while queue:
        curr = queue.pop(0)
        for neighbor in adj.get(curr, []):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)

    return visited, component_edges


def _get_rule_value(note: NoteNode, field: str):
    if field in PROGRESS_QUERY_FIELDS:
        return get_note_progress_query_value(note.custom_fields, field)
    if field == "id":
        return _note_public_id(note)
    if field.startswith("custom_fields."):
        key = field.split(".", 1)[1]
        custom_fields = note.custom_fields or []
        if isinstance(custom_fields, list):
            for item in custom_fields:
                if isinstance(item, list) and len(item) >= 3 and item[0] == key:
                    return item[2]
        elif isinstance(custom_fields, dict):
            return custom_fields.get(key)
        return None

    value = getattr(note, field, None)
    return value


def _matches_rule(note: NoteNode, rule: NoteFilterRule) -> bool:
    field_value = _get_rule_value(note, rule.field)
    op = rule.op
    rule_value = rule.value
    rule_values = list(rule.values or [])

    if op == "eq":
        return field_value == rule_value
    if op == "neq":
        return field_value != rule_value
    if op == "in":
        return field_value in rule_values
    if op == "not_in":
        return field_value not in rule_values
    if op == "contains":
        if field_value is None:
            return False
        return str(rule_value or "").lower() in str(field_value).lower()
    if op == "not_contains":
        if field_value is None:
            return True
        return str(rule_value or "").lower() not in str(field_value).lower()
    if op == "regex_search":
        if field_value is None:
            return False
        try:
            return re.search(str(rule_value or ""), str(field_value)) is not None
        except re.error:
            return False
    if op == "gte":
        return field_value is not None and field_value >= rule_value
    if op == "lte":
        return field_value is not None and field_value <= rule_value
    if op == "between":
        if len(rule_values) < 2 or field_value is None:
            return False
        start, end = rule_values[0], rule_values[1]
        return start <= field_value <= end

    return True


def _apply_sql_rule(query, rule: NoteFilterRule):
    if rule.field.startswith("custom_fields.") or rule.field in PROGRESS_QUERY_FIELDS:
        return query, False
    if rule.field == "id":
        return query, False

    column = getattr(NoteNode, rule.field, None)
    if column is None:
        return query, False

    normalized_value = rule.value
    normalized_values = list(rule.values or [])
    if rule.op == "eq":
        return query.where(column == normalized_value), True
    if rule.op == "neq":
        return query.where(column != normalized_value), True
    if rule.op == "in" and normalized_values:
        return query.where(column.in_(normalized_values)), True
    if rule.op == "not_in" and normalized_values:
        return query.where(~column.in_(normalized_values)), True
    if rule.op == "gte":
        return query.where(column >= normalized_value), True
    if rule.op == "lte":
        return query.where(column <= normalized_value), True
    if rule.op == "between" and len(normalized_values) >= 2:
        return query.where(column >= normalized_values[0]).where(column <= normalized_values[1]), True
    if rule.op == "contains" and rule.field == "title" and normalized_value is not None:
        return query.where(NoteNode.title.contains(str(normalized_value))), True
    if rule.op == "not_contains" and rule.field == "title" and normalized_value is not None:
        return query.where(~NoteNode.title.contains(str(normalized_value))), True

    return query, False


def _sort_notes(notes: List[NoteNode], order_by: str, order_desc: bool) -> List[NoteNode]:
    sort_field = order_by if order_by in ALLOWED_ORDER_FIELDS else "updated_at"
    return sorted(
        notes,
        key=lambda note: (_get_rule_value(note, sort_field) is None, _get_rule_value(note, sort_field)),
        reverse=order_desc
    )


def _load_note_context(user_id: int, session: Session, *, include_edges: bool) -> NoteGraphContext:
    notes = session.exec(select(NoteNode).where(NoteNode.user_id == user_id).where(_active_note_condition())).all()
    edges = []
    if include_edges:
        edges = session.exec(select(NoteEdge).where(NoteEdge.user_id == user_id)).all()
    return NoteGraphContext.from_items(notes, edges)


def _apply_program_matcher(builder, matcher) -> None:
    if matcher.kind == "all":
        builder.all()
        return
    if matcher.kind == "none":
        builder.none()
        return
    if matcher.kind == "id":
        builder.match_id(matcher.ids)
        return
    if matcher.kind == "field":
        if not matcher.field:
            raise HTTPException(status_code=400, detail="field matcher requires a field name")
        is_time_field = matcher.field in {"start_at", "updated_at"}
        if is_time_field and (matcher.time_value is not None or matcher.time_values):
            builder.match_time_field(
                matcher.field,
                matcher.op or "eq",
                time_value=matcher.time_value,
                time_values=matcher.time_values,
            )
            return
        builder.match_field(
            matcher.field,
            matcher.op or "eq",
            value=matcher.value,
            values=matcher.values,
        )
        return
    if matcher.kind == "title_contains":
        builder.match_title(str(matcher.value or ""), ignore_case=matcher.ignore_case)
        return
    if matcher.kind == "full_text_contains":
        builder.match_full_text(str(matcher.value or ""), ignore_case=matcher.ignore_case)
        return
    if matcher.kind == "seed":
        builder.is_seed()
        return
    if matcher.kind == "depth":
        builder.match_depth(min_depth=matcher.min_depth, max_depth=matcher.max_depth)
        return
    if matcher.kind == "relative_month_window":
        builder.relative_month_window(
            field=matcher.field or "start_at",
            start_month_offset=matcher.start_month_offset,
            end_month_offset=matcher.end_month_offset,
        )
        return

    raise HTTPException(status_code=400, detail=f"Unsupported matcher kind: {matcher.kind}")


def _build_program_walker(context: NoteGraphContext, request: NoteProgramRequest) -> NoteWalker:
    walker = NoteWalker(
        context,
        expand=request.program.expand.default,
        select=request.program.select.default,
    )

    for rule in request.program.expand.rules:
        if rule.action == "include":
            builder = walker.expand
        elif rule.action == "filter":
            builder = walker.filter_expand
        else:
            builder = walker.skip_expand
        _apply_program_matcher(builder, rule.matcher)

    for rule in request.program.select.rules:
        if rule.action == "include":
            builder = walker.include
        elif rule.action == "filter":
            builder = walker.filter
        else:
            builder = walker.exclude
        _apply_program_matcher(builder, rule.matcher)

    return walker


def _ensure_seed_ids_exist(context: NoteGraphContext, seed_ids: List[str]) -> None:
    missing = [seed_id for seed_id in seed_ids if context.get_note(seed_id) is None]
    if missing:
        raise HTTPException(status_code=404, detail=f"Seed notes not found: {', '.join(missing)}")


def _normalize_note_program_public_ids(request: NoteProgramRequest, current_user: User, session: Session) -> None:
    def normalize_ids(values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values or []:
            if not _is_numeric_note_ref(str(value)):
                raise HTTPException(status_code=404, detail="Note not found")
            public_ref = _resolve_note_public_ref(str(value), current_user, session)
            if public_ref:
                normalized.append(public_ref)
        return normalized

    request.executor.seed_ids = normalize_ids(request.executor.seed_ids)
    for channel in (request.program.select, request.program.expand):
        for rule in channel.rules:
            if rule.matcher.kind == "id":
                rule.matcher.ids = normalize_ids(rule.matcher.ids)


def _program_matcher_to_filter_rule(matcher) -> Optional[NoteFilterRule]:
    if matcher.kind == "title_contains":
        return NoteFilterRule(field="title", op="contains", value=str(matcher.value or ""))

    if matcher.kind != "field" or not matcher.field:
        return None

    op = matcher.op or "eq"
    if matcher.field in {"start_at", "updated_at"} and (matcher.time_value is not None or matcher.time_values):
        if op == "between":
            values = [
                resolved
                for resolved in (_resolve_time_point_expr(expr) for expr in (matcher.time_values or []))
                if resolved is not None
            ]
            if len(values) < 2:
                return None
            return NoteFilterRule(field=matcher.field, op=op, values=values[:2])

        value = _resolve_time_point_expr(matcher.time_value)
        if value is None:
            return None
        return NoteFilterRule(field=matcher.field, op=op, value=value)

    return NoteFilterRule(
        field=matcher.field,
        op=op,
        value=matcher.value,
        values=list(matcher.values or []),
    )


def _try_execute_note_program_sql_scan(
    request: NoteProgramRequest,
    *,
    current_user: User,
    user_id: int,
    session: Session,
) -> Optional[dict[str, Any]]:
    if request.executor.kind != "scan":
        return None
    if request.program.expand.default or request.program.expand.rules:
        return None
    if request.program.select.default:
        return None

    select_rules = request.program.select.rules
    if not select_rules:
        return None

    first_rule = select_rules[0]
    first_filter = _program_matcher_to_filter_rule(first_rule.matcher)
    first_is_include_all = first_rule.action == "include" and first_rule.matcher.kind == "all"
    first_is_supported_time_filter = (
        first_rule.action == "include"
        and first_filter is not None
        and first_filter.field in {"start_at", "updated_at"}
    )
    if not first_is_include_all and not first_is_supported_time_filter:
        return None

    tail_rules = select_rules[1:]
    if any(rule.action not in {"exclude", "filter"} for rule in tail_rules):
        return None

    query = select(NoteNode).where(NoteNode.user_id == user_id).where(_active_note_condition())
    if first_filter is not None:
        query, handled = _apply_sql_rule(query, first_filter)
        if not handled:
            return None

    filter_rules: list[NoteFilterRule] = []
    exclude_rules: list[NoteFilterRule] = []
    for rule in tail_rules:
        filter_rule = _program_matcher_to_filter_rule(rule.matcher)
        if filter_rule is None:
            return None
        if rule.action == "filter":
            filter_rules.append(filter_rule)
        else:
            exclude_rules.append(filter_rule)

    for filter_rule in filter_rules:
        query, handled = _apply_sql_rule(query, filter_rule)
        if not handled:
            return None

    if not exclude_rules:
        total_nodes = session.exec(select(func.count()).select_from(query.order_by(None).subquery())).one()
        sort_field = request.result.order_by if request.result.order_by in ALLOWED_ORDER_FIELDS else "updated_at"
        sort_column = getattr(NoteNode, sort_field)
        order_expr = sort_column.desc() if request.result.order_desc else sort_column.asc()
        visible_rows = session.execute(
            query
            .with_only_columns(*NOTE_LIST_LOAD_COLUMNS)
            .order_by(order_expr)
            .offset(request.result.skip)
            .limit(request.result.limit)
        ).all()
        visible_mappings = [row._mapping for row in visible_rows]
        if request.result.include_edges:
            visible_refs = _note_mapping_edge_ref_set(visible_mappings)
            visible_edges = _load_edges_between_refs(session, user_id, visible_refs)
        else:
            visible_edges = []
        return {
            "nodes": _serialize_note_program_nodes(
                [note_list_mapping_to_response_dict(note, current_user) for note in visible_mappings],
                include_custom_fields=request.result.include_custom_fields,
            ),
            "edges": _serialize_note_edges_for_note_mappings(visible_edges, visible_mappings),
            "total_nodes": int(total_nodes or 0),
            "total_edges": len(visible_edges),
        }

    if all(rule.field in NOTE_LIST_LOAD_FIELD_NAMES for rule in exclude_rules):
        query = query.options(load_only(*NOTE_LIST_LOAD_COLUMNS))

    candidate_notes = session.exec(query).all()
    filtered_notes = [
        note
        for note in candidate_notes
        if not any(_matches_rule(note, rule) for rule in exclude_rules)
    ]
    sorted_notes = _sort_notes(filtered_notes, request.result.order_by, request.result.order_desc)
    total_nodes = len(sorted_notes)
    visible_nodes = sorted_notes[request.result.skip: request.result.skip + request.result.limit]
    if request.result.include_edges:
        visible_refs = _note_edge_ref_set(visible_nodes)
        visible_edges = _load_edges_between_refs(session, user_id, visible_refs)
    else:
        visible_edges = []

    return {
        "nodes": _serialize_note_program_nodes(
            [_serialize_note_list(note, current_user) for note in visible_nodes],
            include_custom_fields=request.result.include_custom_fields,
        ),
        "edges": _serialize_note_edges_for_nodes(visible_edges, visible_nodes),
        "total_nodes": total_nodes,
        "total_edges": len(visible_edges),
    }


def _get_note_mapping_custom_field(note: Any, key: str) -> Any:
    fields = note.get("custom_fields") or []
    if not isinstance(fields, list):
        return None
    for item in fields:
        if isinstance(item, list) and len(item) >= 3 and item[0] == key:
            return item[2]
        if isinstance(item, dict) and item.get("key") == key:
            return item.get("value")
    return None


def _get_note_mapping_rule_value(note: Any, field: str) -> Any:
    if field in PROGRESS_QUERY_FIELDS:
        return get_note_progress_query_value(note.get("custom_fields"), field)
    if field.startswith("custom_fields."):
        return _get_note_mapping_custom_field(note, field.split(".", 1)[1])
    value = note.get(field)
    return value


def _matches_mapping_rule(note: Any, rule: NoteFilterRule) -> bool:
    field_value = _get_note_mapping_rule_value(note, rule.field)
    op = rule.op
    rule_value = rule.value
    rule_values = list(rule.values or [])

    if op == "eq":
        return field_value == rule_value
    if op == "neq":
        return field_value != rule_value
    if op == "in":
        return field_value in rule_values
    if op == "not_in":
        return field_value not in rule_values
    if op == "contains":
        return field_value is not None and str(rule_value or "").lower() in str(field_value).lower()
    if op == "not_contains":
        return field_value is None or str(rule_value or "").lower() not in str(field_value).lower()
    if op == "regex_search":
        if field_value is None:
            return False
        try:
            return re.search(str(rule_value or ""), str(field_value)) is not None
        except re.error:
            return False
    if op == "gte":
        return field_value is not None and field_value >= rule_value
    if op == "lte":
        return field_value is not None and field_value <= rule_value
    if op == "between":
        if len(rule_values) < 2 or field_value is None:
            return False
        return rule_values[0] <= field_value <= rule_values[1]

    return True


def _select_calendar_summary_candidates(candidates, limit):
    """权重优先；溢出的同权重组按时间跨度均匀取样，不截断年初数据。

    只保留扫描阶段的轻量映射，确定代表项后才加载完整节点。
    """
    groups = {}
    for item in candidates:
        groups.setdefault(item[0], []).append(item)
    selected = []
    for weight in sorted(groups, reverse=True):
        group = groups[weight]
        remaining = limit - len(selected)
        if remaining <= 0:
            break
        if len(group) <= remaining:
            selected.extend(group)
            continue
        group.sort(key=lambda item: (item[1], str(item[2].get("id") or "")))
        times = [item[1] for item in group]
        first, last = times[0], times[-1]
        lower = 0
        for slot in range(remaining):
            # 单个名额取时间中点；多个名额覆盖首尾。相同时间退化为均匀序号。
            fraction = slot / (remaining - 1) if remaining > 1 else 0.5
            upper = len(group) - (remaining - slot)
            if first == last:
                index = min(upper, max(lower, ceil((len(group) - 1) * fraction - 0.5)))
            else:
                target = first + (last - first) * fraction
                index = bisect_left(times, target, lower, upper + 1)
                if index == upper + 1 or (
                    index > lower and target - times[index - 1] <= times[index] - target
                ):
                    # Prefer the first occurrence when timestamps or distances tie.
                    index = bisect_left(times, times[index - 1], lower, index)
            selected.append(group[index])
            lower = index + 1
        break
    return sorted(selected, key=lambda item: (item[1], str(item[2].get("id") or "")))


def _try_execute_note_calendar_summary_sql_scan(
    request: NoteCalendarSummaryRequest,
    *,
    current_user: User,
    user_id: int,
    session: Session,
    defer_response_projection: bool = False,
) -> Optional[dict[str, Any]]:
    query_request = request.query
    if query_request.executor.kind != "scan" or query_request.result.include_edges:
        return None
    if query_request.program.expand.default or query_request.program.expand.rules:
        return None
    if query_request.program.select.default:
        return None

    select_rules = query_request.program.select.rules
    if not select_rules:
        return None
    first_rule = select_rules[0]
    first_filter = _program_matcher_to_filter_rule(first_rule.matcher)
    if first_rule.action != "include" or first_filter is None:
        return None
    if first_filter.field != "start_at" or first_filter.op != "between":
        return None
    tail_rules = select_rules[1:]
    tail_filters: list[NoteFilterRule] = []
    python_exclude_filters: list[NoteFilterRule] = []
    for rule in tail_rules:
        filter_rule = _program_matcher_to_filter_rule(rule.matcher)
        if filter_rule is None:
            return None
        if rule.action == "filter":
            tail_filters.append(filter_rule)
        elif (
            rule.action == "exclude"
            and filter_rule.field.startswith("custom_fields.")
            and filter_rule.op in {"eq", "neq", "in", "not_in", "contains", "not_contains", "regex_search"}
        ):
            python_exclude_filters.append(filter_rule)
        else:
            return None

    buckets = [
        bucket for bucket in request.buckets
        if bucket.key and bucket.end_at > bucket.start_at
    ]
    if not buckets:
        return {"buckets": [], "nodes": [], "total_nodes": 0}
    sorted_buckets = sorted(buckets, key=lambda bucket: (bucket.start_at, bucket.end_at))

    query = select(NoteNode).where(
        NoteNode.user_id == user_id,
        _active_note_condition(),
        NoteNode.weight >= request.min_weight,
        NoteNode.start_at.between(sorted_buckets[0].start_at, max(bucket.end_at for bucket in buckets)),
    )
    query, handled = _apply_sql_rule(query, first_filter)
    if not handled:
        return None
    for filter_rule in tail_filters:
        query, handled = _apply_sql_rule(query, filter_rule)
        if not handled:
            return None

    score_columns = NOTE_CALENDAR_SCORE_COLUMNS
    if python_exclude_filters:
        score_columns += (NoteNode.custom_fields,)
    rows = session.execute(
        query
        .with_only_columns(*score_columns)
        .order_by(NoteNode.start_at.asc())
        .execution_options(yield_per=1024)
    )

    bucket_states: dict[str, dict[str, Any]] = {
        bucket.key: {
            "request": bucket,
            "total_nodes": 0,
            "ranked": [],
            "excluded": {str(value) for value in bucket.exclude_ids},
        }
        for bucket in buckets
    }
    total_nodes = 0
    bucket_index = 0

    for row in rows:
        note = row._mapping
        if any(_matches_mapping_rule(note, rule) for rule in python_exclude_filters):
            continue
        ts = float(note.get("start_at") or 0)
        while bucket_index < len(sorted_buckets) and sorted_buckets[bucket_index].end_at < ts:
            bucket_index += 1
        if bucket_index >= len(sorted_buckets):
            break
        current_bucket = sorted_buckets[bucket_index]
        matched_bucket = current_bucket if current_bucket.start_at <= ts <= current_bucket.end_at else None
        if matched_bucket is None:
            continue
        state = bucket_states[matched_bucket.key]
        state["total_nodes"] += 1
        total_nodes += 1
        if str(note.get("numeric_id")) in state["excluded"] or str(note.get("id")) in state["excluded"]:
            continue
        score = float(note.get("weight") or 0)
        item = (score, ts, {"id": note["id"], "numeric_id": note["numeric_id"]})
        state["ranked"].append(item)

    rows.close()
    for state in bucket_states.values():
        limit = max(1, min(200, int(state["request"].limit or 100)))
        state["ranked"] = _select_calendar_summary_candidates(state["ranked"], limit)

    candidate_numeric_ids: list[int] = []
    candidate_legacy_ids: list[str] = []
    candidate_seen: set[tuple[str, Any]] = set()
    for state in bucket_states.values():
        for _score, _ts, note in state["ranked"]:
            numeric_id = int(note.get("numeric_id") or 0)
            candidate_key: tuple[str, Any]
            if numeric_id > 0:
                candidate_key = ("numeric", numeric_id)
                if candidate_key not in candidate_seen:
                    candidate_numeric_ids.append(numeric_id)
            else:
                legacy_id = str(note.get("id") or "")
                candidate_key = ("id", legacy_id)
                if legacy_id and candidate_key not in candidate_seen:
                    candidate_legacy_ids.append(legacy_id)
            candidate_seen.add(candidate_key)

    full_note_by_key: dict[tuple[str, Any], Any] = {}
    if candidate_numeric_ids or candidate_legacy_ids:
        candidate_query = select(NoteNode).where(NoteNode.user_id == user_id).where(_active_note_condition())
        lookup_conditions = []
        if candidate_numeric_ids:
            lookup_conditions.append(NoteNode.numeric_id.in_(candidate_numeric_ids))
        if candidate_legacy_ids:
            lookup_conditions.append(NoteNode.id.in_(candidate_legacy_ids))
        candidate_query = candidate_query.where(or_(*lookup_conditions))
        full_rows = session.execute(candidate_query.with_only_columns(*NOTE_LIST_LOAD_COLUMNS)).all()
        for row in full_rows:
            note = row._mapping
            numeric_id = int(note.get("numeric_id") or 0)
            if numeric_id > 0:
                full_note_by_key[("numeric", numeric_id)] = note
            full_note_by_key[("id", str(note.get("id") or ""))] = note

    response_buckets: list[dict[str, Any]] = []
    for bucket in buckets:
        state = bucket_states[bucket.key]
        full_notes = []
        for _score, _ts, note in state["ranked"]:
            numeric_id = int(note.get("numeric_id") or 0)
            full_note = full_note_by_key.get(("numeric", numeric_id)) if numeric_id > 0 else None
            if full_note is None:
                full_note = full_note_by_key.get(("id", str(note.get("id") or "")))
            if full_note is not None:
                full_notes.append(full_note)
        nodes = [note_list_mapping_to_response_dict(note, current_user) for note in full_notes]
        response_buckets.append({
            "key": bucket.key,
            "total_nodes": int(state["total_nodes"]),
            "nodes": nodes,
        })

    result = {"buckets": response_buckets, "nodes": [], "total_nodes": int(total_nodes)}
    if defer_response_projection:
        return result
    return _project_calendar_summary_response(result, request)


def _project_calendar_summary_response(result: dict[str, Any], request: NoteCalendarSummaryRequest) -> dict[str, Any]:
    """Public response for direct requests, earlier gateways and oversized snapshots."""
    flat_nodes_by_id: dict[Any, dict[str, Any]] = {}
    for bucket in result["buckets"]:
        for node in bucket["nodes"]:
            if request.compact:
                # The serializer already computes completion progress.
                node["custom_fields"] = [
                    field for field in node.get("custom_fields", [])
                    if field and field[0] in {"source_kind", "__completion_progress_expr", "__anchor_rgb"}
                ]
                node.pop("history", None)
            if request.include_flat_nodes:
                flat_nodes_by_id[node["id"]] = node
    return {**result, "nodes": list(flat_nodes_by_id.values())}


def _calendar_summary_node_safe(value: Any) -> bool:
    """Keep precision for legacy nested values beyond JavaScript's integer range."""
    if isinstance(value, int):
        return abs(value) <= 2**53 - 1
    if isinstance(value, float):
        return isfinite(value)
    if isinstance(value, dict):
        return all(_calendar_summary_node_safe(item) for item in value.values())
    if isinstance(value, list):
        return all(_calendar_summary_node_safe(item) for item in value)
    return True


def _execute_note_program(
    request: NoteProgramRequest,
    *,
    current_user: User,
    user_id: int,
    session: Session,
):
    need_edges = request.result.include_edges or request.executor.kind == "component"
    _normalize_note_program_public_ids(request, current_user, session)
    sql_scan_result = _try_execute_note_program_sql_scan(
        request,
        current_user=current_user,
        user_id=user_id,
        session=session,
    )
    if sql_scan_result is not None:
        return sql_scan_result

    context = _load_note_context(user_id, session, include_edges=need_edges)
    walker = _build_program_walker(context, request)

    if request.executor.kind == "scan":
        walk_result = walker.collect_all(include_edges=request.result.include_edges)
    elif request.executor.kind == "component":
        if not request.executor.seed_ids:
            raise HTTPException(status_code=400, detail="component executor requires seed_ids")
        _ensure_seed_ids_exist(context, request.executor.seed_ids)
        walk_result = walker.collect_component(
            request.executor.seed_ids,
            mode=request.executor.mode,
            max_depth=request.executor.max_depth,
            include_edges=request.result.include_edges,
        )
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported executor kind: {request.executor.kind}")

    sorted_nodes = _sort_notes(walk_result.nodes, request.result.order_by, request.result.order_desc)
    total_nodes = len(sorted_nodes)
    visible_nodes = sorted_nodes[request.result.skip: request.result.skip + request.result.limit]
    visible_ids = _note_edge_ref_set(visible_nodes)

    if request.result.include_edges:
        visible_edges = [
            edge for edge in walk_result.edges
            if edge.source_id in visible_ids and edge.target_id in visible_ids
        ]
    else:
        visible_edges = []

    return {
        "nodes": _serialize_note_program_nodes(
            [_serialize_note_list(note, current_user) for note in visible_nodes],
            include_custom_fields=request.result.include_custom_fields,
        ),
        "edges": _serialize_note_edges_for_nodes(visible_edges, visible_nodes),
        "total_nodes": total_nodes,
        "total_edges": len(visible_edges),
    }


def _calendar_year_month_memos_setting_key(user_id: int) -> str:
    return f"note.calendar.year_month_memos.user.{int(user_id)}"


def _calendar_setting_fields(value: Any, section: str) -> dict:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    if not isinstance(value, dict):
        return {}
    nested = value.get(section)
    return nested if isinstance(nested, dict) else value


def _normalize_calendar_year_month_memos(value: Any) -> dict[str, str]:
    memos: dict[str, str] = {}
    for key, text in _calendar_setting_fields(value, "memos").items():
        memo_key = str(key or "").strip()
        if not CALENDAR_YEAR_MONTH_MEMO_KEY_RE.fullmatch(memo_key):
            continue
        normalized_text = str(text or "").strip()
        if not normalized_text:
            continue
        memos[memo_key] = normalized_text[:200]
    return dict(sorted(memos.items()))


def _normalize_calendar_year_titles(value: Any) -> dict[str, str]:
    titles: dict[str, str] = {}
    for key, text in _calendar_setting_fields(value, "year_titles").items():
        year_key = str(key or "").strip()
        if not CALENDAR_YEAR_TITLE_KEY_RE.fullmatch(year_key):
            continue
        normalized_text = str(text or "").strip()
        if not normalized_text:
            continue
        titles[year_key] = normalized_text[:80]
    return dict(sorted(titles.items()))


# --- Notes ---

@router.get("/", response_model=List[NoteListRead])
def read_notes(
    skip: int = 0,
    limit: int = 128, # Default to 128 as requested
    created_start: Optional[float] = Query(None, description="Filter by start_at >= start"),
    created_end: Optional[float] = Query(None, description="Filter by start_at <= end"),
    updated_start: Optional[float] = Query(None, description="Filter by updated_at >= start"),
    updated_end: Optional[float] = Query(None, description="Filter by updated_at <= end"),
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    '\n    Retrieve notes for the current user.\n    Supports filtering by start_at (mapped from created_*) and update time range.\n    Default limit is 128.\n    '
    return list_notes(skip=skip, limit=limit, created_start=created_start, created_end=created_end, updated_start=updated_start, updated_end=updated_end, current_user=current_user, session=session)


@router.get("/trash", response_model=List[NoteListRead])
def read_deleted_notes(
    skip: int = 0,
    limit: int = 200,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session),
):
    query = (
        select(NoteNode)
        .where(NoteNode.user_id == current_user.id)
        .where(_deleted_note_condition())
        .order_by(NoteNode.deleted_at.desc(), NoteNode.updated_at.desc())
        .offset(skip)
        .limit(limit)
    )
    notes = session.exec(query).all()
    return [_serialize_note_list(note, current_user) for note in notes]


@router.post("/query", response_model=NoteQueryResponse)
def query_notes(
    request: NoteQueryRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Query a reusable note set using a generic scope + rules model.
    """
    scope = request.scope
    query = select(NoteNode).where(NoteNode.user_id == current_user.id).where(_active_note_condition())

    edge_pool: List[NoteEdge] = []
    if scope.mode in {"planetary", "satellite"}:
        if not scope.seed_note_id:
            raise HTTPException(status_code=400, detail="seed_note_id is required for graph scopes")
        note_ids, edge_pool = _get_component_note_ids(
            scope.seed_note_id,
            scope.mode,
            current_user.id,
            session
        )
        if not note_ids:
            return {"nodes": [], "edges": [], "total_nodes": 0, "total_edges": 0}
        numeric_note_ids = [int(note_id) for note_id in note_ids if str(note_id).isdecimal()]
        query = query.where(NoteNode.numeric_id.in_(numeric_note_ids))

    python_rules: List[NoteFilterRule] = []
    for rule in request.rules:
        query, handled = _apply_sql_rule(query, rule)
        if not handled:
            python_rules.append(rule)

    candidate_notes = session.exec(query).all()
    filtered_notes = [note for note in candidate_notes if all(_matches_rule(note, rule) for rule in python_rules)]
    sorted_notes = _sort_notes(filtered_notes, request.order_by, request.order_desc)

    total_nodes = len(sorted_notes)
    visible_notes = sorted_notes[request.skip: request.skip + request.limit]
    visible_ids = _note_edge_ref_set(visible_notes)

    if request.include_edges:
        if not edge_pool:
            edge_pool = session.exec(select(NoteEdge).where(NoteEdge.user_id == current_user.id)).all()
        visible_edges = [
            edge for edge in edge_pool
            if edge.source_id in visible_ids and edge.target_id in visible_ids
        ]
    else:
        visible_edges = []

    return {
        "nodes": [_serialize_note_list(note, current_user) for note in visible_notes],
        "edges": _serialize_note_edges_for_nodes(visible_edges, visible_notes),
        "total_nodes": total_nodes,
        "total_edges": len(visible_edges)
    }


@router.post("/query-program", response_model=NoteProgramResponse)
def query_note_program(
    request: NoteProgramRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Execute a walker-style filtering program over the current user's note graph.
    """
    return _execute_note_program(request, current_user=current_user, user_id=current_user.id, session=session)


@router.post("/query-program/calendar-summary", response_model=NoteCalendarSummaryResponse)
def query_note_calendar_summary(
    request: NoteCalendarSummaryRequest,
    http_request: Request,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Execute the calendar scan as bucket summaries so large year/volume/era views
    do not need every matching node serialized and sent to the browser.
    """
    _normalize_note_program_public_ids(request.query, current_user, session)
    project_in_node = _accepts_notes_snapshot(http_request, CALENDAR_SUMMARY_MEDIA_TYPE)
    result = _try_execute_note_calendar_summary_sql_scan(
        request,
        current_user=current_user,
        user_id=current_user.id,
        session=session,
        defer_response_projection=project_in_node,
    )
    if result is None:
        raise HTTPException(status_code=400, detail="Unsupported calendar summary query")
    if project_in_node:
        # Apply the existing public note schema before sending the private snapshot.
        # A legacy row that cannot be represented losslessly keeps the Python response.
        try:
            snapshot = NoteCalendarSummaryResponse.model_validate(result).model_dump(mode="json", exclude={"nodes"})
            if _calendar_summary_node_safe(snapshot):
                response = _notes_snapshot_response(
                    {**snapshot, "compact": request.compact, "include_flat_nodes": request.include_flat_nodes},
                    CALENDAR_SUMMARY_MEDIA_TYPE,
                )
                if response is not None:
                    return response
        except (ValueError, TypeError):
            pass
        return _project_calendar_summary_response(result, request)
    return result


@router.post("/batch-update", response_model=NoteBatchUpdateResponse)
def batch_update_notes(
    request: NoteBatchUpdateRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Batch update notes for the current user.
    """
    requested_note_ids = [str(note_id).strip() for note_id in request.ids if str(note_id).strip()]
    if not requested_note_ids or any(not _is_numeric_note_ref(note_id) for note_id in requested_note_ids):
        raise HTTPException(status_code=400, detail="ids is required")
    numeric_ids = [int(note_id) for note_id in requested_note_ids]

    patch = request.patch.model_dump(exclude_unset=True)
    if not patch:
        raise HTTPException(status_code=400, detail="patch is required")
    if patch.get("weight") is not None and patch.get("weight_delta") is not None:
        raise HTTPException(status_code=400, detail="weight and weight_delta cannot be used together")

    notes = session.exec(
        select(NoteNode).where(
            NoteNode.user_id == current_user.id,
            NoteNode.numeric_id.in_(numeric_ids),
            _active_note_condition(),
        )
    ).all()

    note_by_id = {int(note.numeric_id): note for note in notes if note.numeric_id is not None}
    ordered_notes = [note_by_id[note_id] for note_id in numeric_ids if note_id in note_by_id]

    from backend.core.notes import anchor_category
    from backend.core.notes.management import _trigger_anchor_jobs_after_save

    updated_notes: List[NoteNode] = []
    anchor_dependents: list[NoteNode] = []
    weight_changes: list[NoteNode] = []

    for note in ordered_notes:
        next_patch = dict(patch)
        if "private_level" in next_patch and next_patch["private_level"] is not None:
            next_patch["private_level"] = int(next_patch["private_level"])
        if "weight_delta" in next_patch and next_patch["weight_delta"] is not None:
            delta = int(next_patch.pop("weight_delta"))
            next_patch["weight"] = int(note.weight or 0) + delta
        elif "weight" in next_patch and next_patch["weight"] is not None:
            next_patch["weight"] = int(next_patch["weight"])

        preview = _prepare_note_update_data(note, next_patch)
        if all(getattr(note, key) == value for key, value in preview.items()):
            continue
        # This admitted route can reload ahead of the shared lifecycle provider.
        lifecycle = {"anchor_dependents": anchor_dependents} if hasattr(anchor_category, "stage_anchor_lifecycle") else {}
        changed_fields = stage_note_update(session, note, NoteUpdate(**next_patch),
                                           source_kind="batch_update", **lifecycle)
        if changed_fields is None:
            session.rollback()
            raise HTTPException(status_code=409, detail="有笔记正在更新，请重试")
        if not changed_fields:
            continue
        updated_notes.append(note)
        if "weight" in changed_fields:
            weight_changes.append(note)

    if updated_notes:
        session.commit()
        for note in updated_notes:
            session.refresh(note)
        for child in anchor_dependents:
            _broadcast_note_resource_update(child, source_kind="anchor-category")
        for note in weight_changes:
            _trigger_anchor_jobs_after_save(note, session)

    return {
        "updated_count": len(updated_notes),
        "notes": [_serialize_note_list(note, current_user) for note in updated_notes],
    }


CALENDAR_WORKLOAD_MEDIA_TYPE = "application/vnd.codeyun.calendar-workload-snapshot+json"
CALENDAR_MEMOS_MEDIA_TYPE = "application/vnd.codeyun.calendar-memos-snapshot+json"
CALENDAR_SUMMARY_MEDIA_TYPE = "application/vnd.codeyun.calendar-summary-snapshot+json"
NOTE_CATEGORY_PALETTE_MEDIA_TYPE = "application/vnd.codeyun.note-category-palette-snapshot+json"
CODEX_WEEKLY_QUOTA_ACCESS_TYPE = "application/vnd.codeyun.codex-weekly-quota-access+json"
NOTES_SNAPSHOT_MAX_BYTES = 512 * 1024


def _accepts_notes_snapshot(request: Request, media_type: str) -> bool:
    # A direct request from Nginx during rollback must receive the public view.
    return (
        request.headers.get("accept") == media_type
        and request.client is not None
        and request.client.host == request.url.hostname == "127.0.0.1"
        and not any(name in request.headers for name in ("x-forwarded-for", "x-forwarded-proto"))
    )


def _notes_snapshot_response(snapshot: dict, media_type: str) -> JSONResponse | None:
    response = JSONResponse(
        snapshot, media_type=media_type, headers={"Cache-Control": "private, no-store", "Vary": "Accept"},
    )
    return response if len(response.body) <= NOTES_SNAPSHOT_MAX_BYTES else None


@router.get("/calendar/workload")
def get_calendar_workload(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    """展示已归档的 Codex 工时，新增数据由灵网提供。"""
    from backend.core.notes.calendar_workload import project_calendar_workload, read_calendar_workload_snapshot
    from backend.core.settings import get_settings

    snapshot = read_calendar_workload_snapshot(
        session, owner_id=current_user.id, lingnet_directory=get_settings().data_dir / "lingnet",
    )
    if _accepts_notes_snapshot(request, CALENDAR_WORKLOAD_MEDIA_TYPE):
        response = _notes_snapshot_response(snapshot, CALENDAR_WORKLOAD_MEDIA_TYPE)
        if response is not None:
            return response
    result = project_calendar_workload(snapshot)
    return JSONResponse(result, headers={"Cache-Control": "private, no-store", "Vary": "Accept"})


@router.get("/calendar/year-month-memos", response_model=CalendarYearMonthMemosRead)
def get_calendar_year_month_memos(
    request: Request,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    setting_key = _calendar_year_month_memos_setting_key(current_user.id)
    row = session.get(AppSetting, setting_key)
    value = row.value if row else None
    updated_at = row.updated_at if row else None
    if _accepts_notes_snapshot(request, CALENDAR_MEMOS_MEDIA_TYPE):
        # Send ordered pairs so JS cannot reorder numeric keys before resolving
        # duplicates such as "2026 " and "2026". Python handles unusual legacy
        # shapes whose numeric keys or string coercion depend on its runtime.
        memos = _calendar_setting_fields(value, "memos")
        titles = _calendar_setting_fields(value, "year_titles")
        if all(isinstance(key, str) and key.isascii() and (text is None or isinstance(text, str))
               for fields in (memos, titles) for key, text in fields.items()):
            response = _notes_snapshot_response({
                "memo_entries": list(memos.items()), "title_entries": list(titles.items()), "updated_at": updated_at,
            }, CALENDAR_MEMOS_MEDIA_TYPE)
            if response is not None:
                return response
    return {
        "memos": _normalize_calendar_year_month_memos(value),
        "year_titles": _normalize_calendar_year_titles(value),
        "updated_at": updated_at,
    }


@router.put("/calendar/year-month-memos", response_model=CalendarYearMonthMemosRead)
def update_calendar_year_month_memos(
    request: CalendarYearMonthMemosUpdate,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    setting_key = _calendar_year_month_memos_setting_key(current_user.id)
    now = time.time()
    row = session.get(AppSetting, setting_key)
    if row is None:
        row = AppSetting(key=setting_key)
    existing_value = row.value if row else None
    memos = (
        _normalize_calendar_year_month_memos(request.memos)
        if request.memos is not None
        else _normalize_calendar_year_month_memos(existing_value)
    )
    year_titles = (
        _normalize_calendar_year_titles(request.year_titles)
        if request.year_titles is not None
        else _normalize_calendar_year_titles(existing_value)
    )
    row.value = {
        "version": CALENDAR_YEAR_MONTH_MEMOS_SETTING_VERSION,
        "memos": memos,
        "year_titles": year_titles,
    }
    row.updated_at = now
    session.add(row)
    session.commit()
    return {"memos": memos, "year_titles": year_titles, "updated_at": now}


def _submit_calendar_title(period: str, current_user: User):
    from backend.core.jobs.local_runtime import submit_local_job_once, serialize_local_job_run
    if not re.fullmatch(r"[0-9]{4}(?:-(?:0[1-9]|1[0-2]))?", period) or not 1 <= int(period[:4]) <= 9998:
        raise HTTPException(422, "日期格式不正确")
    run, _ = submit_local_job_once(job_type="notes.calendar-title", user_id=current_user.id,
        payload={"user_id": current_user.id, "period": period},
        dedup_key=f"calendar-title:{current_user.id}:{period}")
    return serialize_local_job_run(run)


@router.post("/calendar/months/{month}/regenerate-title")
def regenerate_calendar_month_title(month: str, current_user: User = Depends(get_current_active_user)):
    return _submit_calendar_title(month, current_user)


@router.post("/calendar/years/{year}/regenerate-title")
def regenerate_calendar_year_title(year: str, current_user: User = Depends(get_current_active_user)):
    return _submit_calendar_title(year, current_user)


@router.post("/{note_id}/ai-categorize", response_model=AiNoteCategorizeResponse)
def ai_categorize_note(
    note_id: str,
    payload: AiNoteCategorizeRequest,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    note = _get_accessible_note(note_id, current_user, session)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    palette_items = _build_note_type_palette_response(note.user_id, session).get("items", [])
    if not palette_items:
        palette_items = _default_note_type_palette_items()
    category_items = _filter_note_auto_classification_category_items(palette_items)

    resolved_provider, resolved_base_url, resolved_api_key, resolved_model = _resolve_note_ai_runtime_config(
        payload,
        current_user=current_user,
        session=session,
    )
    extra_providers = list_user_ai_chat_custom_provider_configs(session, current_user.id)
    system_prompt, user_prompt = _build_note_ai_prompt(note, palette_items=category_items, session=session)

    try:
        ai_response = ai_chat.chat_with_provider(
            provider_id=resolved_provider,
            base_url=resolved_base_url,
            api_key=resolved_api_key,
            messages=[{"role": "user", "content": user_prompt}],
            model=resolved_model or None,
            system_prompt=system_prompt,
            temperature=0,
            extra_providers=extra_providers,
        )
    except (OllamaClientError, AiChatUserConfigError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed = _extract_note_ai_json(ai_response.get("content"))
    allowed_category_keys = {
        str(item.get("key") or "").strip()
        for item in category_items
        if str(item.get("key") or "").strip()
    }
    allowed_form_keys = {item["key"] for item in NOTE_AI_FORM_OPTIONS}

    ai_primary_category = _normalize_note_ai_choice(
        parsed.get("primary_category"),
        field_label="分类",
        allowed_keys=allowed_category_keys,
    )
    forced_primary_category, _matched_domain_terms = _resolve_note_ai_forced_title_category(
        note.title,
        palette_items=category_items,
    )
    primary_category = forced_primary_category or ai_primary_category
    note_form = _normalize_note_ai_choice(
        parsed.get("note_form"),
        field_label="形态",
        allowed_keys=allowed_form_keys,
    )

    taxonomy_payload = _build_legacy_fields_from_taxonomy(
        [{"key": primary_category, "weight": 100}],
        primary_category,
        note_form,
        note.note_scene or note.note_kind or NOTE_SCENE_DEFAULT,
    )
    previous_primary_category = str(note.primary_category or NOTE_CATEGORY_DEFAULT)
    from backend.core.notes import anchor_category

    preserve_anchor = getattr(anchor_category, "preserve_anchor_category_metadata", None)
    if preserve_anchor and (previous_primary_category.startswith("anchor:")
                            or _get_custom_field_value(note.custom_fields, "__dormant_anchor_categories")):
        preserve_anchor(note, taxonomy_payload, explicit=True)
    changed_fields = {
        field: value
        for field, value in taxonomy_payload.items()
        if getattr(note, field) != value
    }
    response_note = note
    if changed_fields:
        _append_note_history(note, changed_fields, int(time.time()))
        _record_note_metadata_feedback_safely(
            session,
            note=note,
            updates=changed_fields,
            source_kind="ai_categorize",
            source_ref_id=NOTE_AI_APP_ID,
        )
        for field, value in changed_fields.items():
            setattr(note, field, value)
        note.updated_at = time.time()
        session.add(note)
        if (str(note.primary_category or NOTE_CATEGORY_DEFAULT) != previous_primary_category
                and not _get_custom_field_value(note.custom_fields, LINGNET_DIARY_SOURCE_FIELD)):
            diary_date = _get_custom_field_value(note.custom_fields, CODEX_DIARY_DATE_FIELD)
            if isinstance(diary_date, str) and diary_date.strip():
                session.flush()
                response_note, _absorbed_note_ids = _reaggregate_codex_diary_category_notes(
                    session,
                    user_id=note.user_id,
                    diary_date=diary_date.strip(),
                    category_key=str(note.primary_category or NOTE_CATEGORY_DEFAULT),
                )
                response_note = response_note or note
        session.commit()
        session.refresh(response_note)

    category_label_map = {
        str(item.get("key") or "").strip(): str(item.get("label") or "").strip() or str(item.get("key") or "").strip()
        for item in category_items
    }
    form_label_map = {item["key"]: item["label"] for item in NOTE_AI_FORM_OPTIONS}
    summary = " / ".join([
        category_label_map.get(primary_category, primary_category),
        form_label_map.get(note_form, note_form),
    ])
    note_payload = _serialize_note_read(response_note, current_user)
    if not isinstance(note_payload.get("custom_fields"), list):
        note_payload["custom_fields"] = []

    return {
        "app": NOTE_AI_APP_ID,
        "provider": resolved_provider,
        "model": str(ai_response.get("model") or resolved_model or ""),
        "summary": f"已标记为 {summary}",
        "note": note_payload,
    }


@router.get("/category-palette", response_model=NoteCategoryPaletteResponse)
@router.get("/type-palette", response_model=NoteCategoryPaletteResponse)
def get_note_category_palette(
    request: Request,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    if _accepts_notes_snapshot(request, NOTE_CATEGORY_PALETTE_MEDIA_TYPE):
        from backend.core.notes import diary_management

        # The HTTP route can reload while an older shared provider still serves
        # requests. It continues to return the Python view until the staged release.
        read_palette = getattr(diary_management, "read_note_category_palette", None)
        if read_palette is not None:
            snapshot = read_palette(current_user.id, session)
            groups = ("preferred_items", "discovered_items")
            if all(abs(item["order"]) <= 2**53 - 1 for group in groups for item in snapshot[group]):
                candidates = {
                    group: [{**item, "sort_label": item["label"].lower()} for item in snapshot[group]]
                    for group in groups
                }
                response = _notes_snapshot_response({**snapshot, **candidates}, NOTE_CATEGORY_PALETTE_MEDIA_TYPE)
                if response is not None:
                    return response
            return diary_management.project_note_category_palette(snapshot)
    return _build_note_type_palette_response(current_user.id, session)


@router.get("/category-palette/{category_key}/can-delete")
@router.get("/type-palette/{category_key}/can-delete")
def can_delete_note_category_palette_item(
    category_key: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    return {
        "can_delete": category_key != NOTE_CATEGORY_UNCATEGORIZED and not category_key.startswith("anchor:")
        and not _is_note_type_in_use(current_user.id, category_key, session)
    }


@router.put("/category-palette", response_model=NoteCategoryPaletteResponse)
@router.put("/type-palette", response_model=NoteCategoryPaletteResponse)
def update_note_category_palette(
    request: NoteCategoryPaletteUpdateRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    items = _normalize_note_type_palette_items([item.model_dump() for item in request.items])
    if not any(item["key"] == NOTE_CATEGORY_UNCATEGORIZED for item in items):
        items.insert(0, next(
            item for item in _default_note_type_palette_items()
            if item["key"] == NOTE_CATEGORY_UNCATEGORIZED
        ))
    existing = _load_note_type_palette_items(current_user.id, session) or _default_note_type_palette_items()
    provided = {item["key"] for item in items}
    items.extend(item for item in existing if item["key"].startswith("anchor:") and item["key"] not in provided)
    # Anchor titles need not be unique. Notes own their titles and IDs.
    _ensure_note_type_labels_unique([item for item in items if not item["key"].startswith("anchor:")])
    next_keys = {item["key"] for item in items}
    existing_keys = {item["key"] for item in existing}
    removed_keys = {key for key in existing_keys if key not in next_keys}
    blocked_keys = sorted(_find_in_use_note_type_keys(current_user.id, removed_keys, session))
    if blocked_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete categories that are still in use: {', '.join(blocked_keys)}",
        )
    setting_key = build_note_category_palette_setting_key(current_user.id)
    row = session.get(AppSetting, setting_key)
    if row is None:
        row = AppSetting(key=setting_key)
    previous = row.value if isinstance(row.value, dict) else {}
    retired = set(previous.get("retired_keys", ()))
    row.value = {**previous, "items": [item for item in items if item["key"] not in retired]}
    row.updated_at = time.time()
    session.add(row)
    session.commit()
    return _build_note_type_palette_response(current_user.id, session)


@router.delete("/category-palette/{category_key}", response_model=NoteCategoryPaletteResponse)
def remove_virtual_note_category(
    category_key: str,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    """Remove a virtual category and detach it from notes, including the trash."""
    from backend.core.notes.anchor_category import ANCHOR_CATEGORY_PREFIX

    if category_key == NOTE_CATEGORY_UNCATEGORIZED or category_key.startswith(ANCHOR_CATEGORY_PREFIX):
        raise HTTPException(status_code=400, detail="只能移除旧分类")
    user_id = current_user.id
    setting_key = build_note_category_palette_setting_key(user_id)
    row = session.get(AppSetting, setting_key) or AppSetting(key=setting_key)
    previous = row.value if isinstance(row.value, dict) else {}
    retired = set(previous.get("retired_keys", ()))
    if category_key not in retired and category_key not in _get_note_type_palette_keys(user_id, session):
        raise HTTPException(status_code=404, detail="找不到该旧分类")

    fields = (NoteNode.id, NoteNode.numeric_id, NoteNode.user_id, NoteNode.version, NoteNode.primary_category,
              NoteNode.note_categories, NoteNode.node_type, NoteNode.note_types, NoteNode.note_kind, NoteNode.note_form,
              NoteNode.note_scene, NoteNode.color, NoteNode.deleted_at, NoteNode.history, NoteNode.updated_at)
    notes = session.exec(select(NoteNode).where(NoteNode.user_id == user_id).options(load_only(*fields))).all()
    now = time.time()
    updated = []
    for note in notes:
        categories = _resolve_effective_note_categories_payload(
            note.note_categories, note.primary_category, note.note_types, note.node_type, note.note_kind, note.color,
        )
        remaining = [item for item in categories if item["key"] != category_key]
        if len(remaining) == len(categories):
            continue
        version = int(note.version or 1)
        claim = session.execute(update(NoteNode)
            .where(NoteNode.id == note.id, NoteNode.user_id == user_id, func.coalesce(NoteNode.version, 1) == version)
            .values(version=version + 1).execution_options(synchronize_session=False))
        if claim.rowcount != 1:
            session.rollback()
            raise HTTPException(status_code=409, detail="有笔记正在更新，请重试")
        taxonomy = _build_legacy_fields_from_taxonomy(
            remaining, NOTE_CATEGORY_UNCATEGORIZED, note.note_form, note.note_scene or note.note_kind,
        )
        _append_note_history(note, taxonomy, int(now))
        for field, value in taxonomy.items():
            setattr(note, field, value)
        note.version = version + 1
        note.updated_at = now
        updated.append(note)

    items = [item for item in (_load_note_type_palette_items(user_id, session) or _default_note_type_palette_items())
             if item["key"] != category_key]
    row.value = {**previous, "items": items, "retired_keys": sorted(retired | {category_key})}
    row.updated_at = now
    session.add(row)
    session.commit()
    for note in updated:
        if not note.deleted_at:
            _broadcast_note_resource_update(note, updated_by_user_id=user_id, source_kind="category-removal")
    return _build_note_type_palette_response(user_id, session)


@router.post("/category-palette/merge", response_model=NoteCategoryPaletteResponse)
@router.post("/type-palette/merge", response_model=NoteCategoryPaletteResponse)
def merge_note_category_palette_item(
    request: NoteCategoryMergeRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    source_key = str(request.source_key or "").strip()
    target_key = str(request.target_key or "").strip()
    if not source_key or not target_key:
        raise HTTPException(status_code=400, detail="source_key and target_key are required")
    if source_key == target_key:
        raise HTTPException(status_code=400, detail="source_key and target_key must be different")
    if source_key == NOTE_CATEGORY_UNCATEGORIZED or source_key.startswith("anchor:"):
        raise HTTPException(status_code=400, detail="只能合并旧分类")

    palette_keys = _get_note_type_palette_keys(current_user.id, session)
    if source_key not in palette_keys:
        raise HTTPException(status_code=404, detail=f"Category not found: {source_key}")
    if target_key not in palette_keys:
        raise HTTPException(status_code=404, detail=f"Category not found: {target_key}")

    changed = False
    diary_groups_to_reaggregate: set[tuple[str, str]] = set()
    now = time.time()
    notes = session.exec(
        select(NoteNode).where(NoteNode.user_id == current_user.id).where(_active_note_condition())
    ).all()
    for note in notes:
        effective_note_categories = _resolve_effective_note_categories_payload(
            note.note_categories,
            note.primary_category,
            note.note_types,
            note.node_type,
            note.note_kind,
            note.color,
        )
        merged_note_categories, did_change = merge_note_types(
            effective_note_categories,
            source_key=source_key,
            target_key=target_key,
            fallback_type=note.primary_category or NOTE_CATEGORY_DEFAULT,
        )
        if not did_change:
            continue
        taxonomy_payload = _build_legacy_fields_from_taxonomy(
            merged_note_categories,
            derive_primary_category(merged_note_categories, fallback_category=note.primary_category or NOTE_CATEGORY_DEFAULT),
            note.note_form or NOTE_FORM_DEFAULT,
            note.note_scene or note.note_kind or NOTE_SCENE_DEFAULT,
        )
        for field, value in taxonomy_payload.items():
            setattr(note, field, value)
        note.updated_at = now
        session.add(note)
        diary_date = _get_custom_field_value(note.custom_fields, CODEX_DIARY_DATE_FIELD)
        if (isinstance(diary_date, str) and diary_date.strip()
                and not _get_custom_field_value(note.custom_fields, LINGNET_DIARY_SOURCE_FIELD)):
            diary_groups_to_reaggregate.add(
                (diary_date.strip(), str(note.primary_category or NOTE_CATEGORY_DEFAULT))
            )
        changed = True

    if changed:
        session.flush()
        for diary_date, category_key in sorted(diary_groups_to_reaggregate):
            _reaggregate_codex_diary_category_notes(
                session,
                user_id=current_user.id,
                diary_date=diary_date,
                category_key=category_key,
            )
        session.commit()

    return _build_note_type_palette_response(current_user.id, session)


@router.post("/codex-diary/import-runs", response_model=CodexDiaryImportRunRead)
def create_codex_diary_import_run(
    req: CodexDiaryImportRunRequest,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    return submit_diary_import(req, current_user, session)


@router.post('/diary/import-runs', response_model=CodexDiaryImportRunRead)
def create_diary_import_run(req: DiaryImportRunRequest, current_user: User = Depends(get_current_active_user),
                            session: Session = Depends(get_session)):
    """Default daily report source is Lingnet; the old Codex endpoint stays compatible."""
    return create_codex_diary_import_run(req, current_user=current_user, session=session)


@router.get("/diary/import-runs/{run_id}", response_model=CodexDiaryImportRunRead)
@router.get("/codex-diary/import-runs/{run_id}", response_model=CodexDiaryImportRunRead)
def get_codex_diary_import_run(
    run_id: str,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    run = session.get(CodexDiaryImportRun, run_id)
    if run is None or run.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Codex diary import run not found")
    session.refresh(run)
    return _serialize_codex_diary_import_run(run, current_user=current_user, session=session)


@router.get("/codex-weekly-quota")
def get_codex_weekly_quota_snapshots(
    request: Request,
    current_user: User = Depends(get_current_active_user),
):
    del current_user
    if _accepts_notes_snapshot(request, CODEX_WEEKLY_QUOTA_ACCESS_TYPE):
        return Response(status_code=204, headers={"Cache-Control": "private, no-store", "Vary": "Accept"})
    return {"snapshots": list_codex_weekly_quota_snapshots()}


@router.get("/metadata-feedback/status")
def get_metadata_feedback_status(
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    return get_note_metadata_feedback_status(session)


@router.post("/metadata-feedback/optimization-runs")
def create_metadata_feedback_optimization_run(
    req: NoteMetadataFeedbackOptimizationRunRequest | None = None,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    trigger_reason = (req.trigger_reason if req else "manual").strip() or "manual"
    run = create_note_metadata_feedback_optimization_run(
        session,
        trigger_reason=trigger_reason,
        enqueue=True,
        require_auto_conditions=False,
    )
    if run is None:
        raise HTTPException(status_code=409, detail="暂时不满足优化任务触发条件")
    return serialize_note_metadata_feedback_optimization_run(run)


@router.get("/metadata-feedback/optimization-runs/{run_id}")
def get_metadata_feedback_optimization_run(
    run_id: str,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    run = session.get(NoteMetadataFeedbackOptimizationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Metadata feedback optimization run not found")
    return serialize_note_metadata_feedback_optimization_run(run)


@router.post("/", response_model=NoteRead)
def create_note(
    note: NoteCreate,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Create a new note.
    """
    db_note = build_note_node(note, current_user.id, session)
    session.add(db_note)
    session.commit()
    session.refresh(db_note)
    from backend.core.notes.management import _trigger_anchor_jobs_after_save
    _trigger_anchor_jobs_after_save(db_note, session)
    return _serialize_note_read(db_note, current_user)


@router.post("/merge", response_model=NoteRead)
def consolidate_notes(
    request: NoteMergeRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session),
):
    """Version-checked consolidation, preserving originals and incoming/outgoing links."""
    note = merge_notes(session, current_user.id, request)
    _broadcast_note_resource_update(note, updated_by_user_id=current_user.id,
                                    mutation_id=request.mutation_id, source_kind='user')
    return _serialize_note_read(note, current_user)


@router.get("/{note_id}", response_model=NoteRead)
def read_note(
    note_id: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """读取当前用户可见的笔记；查询与日记运行时由稳定提供方持有。"""
    return get_note(note_id, current_user, session)

@router.get("/{note_id}/connected-component", response_model=GraphData)
def get_connected_component(
    note_id: str,
    mode: str = Query("planetary", description="Mode: 'planetary' (default) or 'satellite'"),
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Get the weakly connected component containing the given note.
    mode='satellite': Ignore incoming edges to the center note (only outgoing).
    """
    note_ids, edges = _get_component_note_ids(note_id, mode, current_user.id, session)
    nodes = session.exec(
        select(NoteNode).where(
            NoteNode.user_id == current_user.id,
            NoteNode.numeric_id.in_([int(note_id) for note_id in note_ids if str(note_id).isdecimal()]),
            _active_note_condition(),
        )
    ).all()
    component_refs = _note_edge_ref_set(nodes)
    component_edges = [edge for edge in edges if str(edge.source_id) in component_refs and str(edge.target_id) in component_refs]
    return {
        "nodes": [_serialize_note_list(note, current_user) for note in nodes],
        "edges": _serialize_note_edges_for_nodes(component_edges, nodes),
    }

class NoteFormatConversionRequest(BaseModel):
    base_version: int = Field(ge=1)
    source_format: Literal['markdown', 'html']
    target_format: Literal['markdown', 'html']
    content: str
    mutation_id: str = Field(min_length=1, max_length=128)


@router.post('/{note_id}/convert-format', response_model=NoteRead)
def convert_note_format(
    note_id: str,
    request: NoteFormatConversionRequest,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session),
):
    """Explicit conversion of text formats with a full-body backup and atomic version guard.

Ordinary editing keeps format immutable. Structured Plate documents are deliberately
excluded: they require a converter for their tree/schema and collaboration state.
"""
    note = _get_accessible_note(note_id, current_user, session)
    if not note or note.user_id != current_user.id:
        raise HTTPException(404, 'Note not found')
    history = json.loads(json.dumps(note.history or []))
    prior = next((h for h in history if h.get('f') == 'format_conversion'
                  and h.get('mutation_id') == request.mutation_id), None)
    digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    if prior:
        if prior.get('fingerprint') != digest:
            raise HTTPException(409, 'Mutation ID reused with different input')
        return _serialize_note_read(note, current_user)
    if note.version != request.base_version or note.format_type != request.source_format:
        raise HTTPException(409, 'Note changed; reread before converting')
    try:
        validate_note_body(request.target_format, request.content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    now = time.time()
    history.append({'ts': int(now), 'f': 'format_conversion',
                    'mutation_id': request.mutation_id, 'fingerprint': digest,
                    'v': {'format_type': note.format_type, 'content': note.content}})
    result = session.execute(update(NoteNode).where(
        NoteNode.id == note.id, NoteNode.user_id == current_user.id,
        NoteNode.version == request.base_version, _active_note_condition(),
    ).values(content=request.content, format_type=request.target_format,
             version=request.base_version + 1, history=history, updated_at=now)
      .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        session.rollback()
        raise HTTPException(409, 'Concurrent note change; reread before converting')
    session.commit()
    session.refresh(note)
    _broadcast_note_resource_update(note, updated_by_user_id=current_user.id,
                                    mutation_id=request.mutation_id, source_kind='user')
    return _serialize_note_read(note, current_user)


@router.put("/{note_id}", response_model=NoteRead)
def update_note(
    note_id: str,
    note_in: NoteUpdate,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    '\n    Update a note.\n\n    Same field-level optimistic rules as /api/note-docs, with the same atomic\n    version claim (claim_note_version), so saves from either surface cannot\n    overwrite each other. A lost claim discards the attempt and rechecks fields.\n    '
    return save_note(note_id, note_in, current_user, session)

@router.delete("/{note_id}")
def delete_note(
    note_id: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Delete a note.
    """
    db_note = _get_accessible_note_by_any_ref(
        note_id,
        current_user,
        session,
        include_deleted=True,
    )
    if not db_note:
        raise HTTPException(status_code=404, detail="Note not found")
    if db_note.deleted_at and db_note.deleted_at > 0:
        return {"ok": True}
    from backend.core.notes import anchor_category

    if not claim_note_version(session, db_note, int(db_note.version or 1)):
        session.rollback()
        raise HTTPException(status_code=409, detail="该笔记正在更新，请重试")
    now = time.time()
    db_note.deleted_at = now
    db_note.deleted_by_user_id = current_user.id
    db_note.updated_at = now
    db_note.version = max(int(db_note.version or 1), 1) + 1
    stage_lifecycle = getattr(anchor_category, "stage_anchor_lifecycle", None)
    anchor_dependents = stage_lifecycle(session, db_note, active=False, deleted=True) if stage_lifecycle else []
    note_refs = note_ref_aliases(db_note)
    session.exec(
        delete(NoteEdge).where(
            NoteEdge.user_id == current_user.id,
            or_(NoteEdge.source_id.in_(note_refs), NoteEdge.target_id.in_(note_refs)),
        )
    )
    session.add(db_note)
    session.commit()
    session.refresh(db_note)
    _broadcast_note_resource_update(db_note)
    for child in anchor_dependents:
        _broadcast_note_resource_update(child, source_kind="anchor-category")
    return {"ok": True}


@router.post("/{note_id}/restore", response_model=NoteRead)
def restore_note(
    note_id: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session),
):
    db_note = _get_accessible_note_by_any_ref(note_id, current_user, session, include_deleted=True)
    if not db_note:
        raise HTTPException(status_code=404, detail="Note not found")
    if not db_note.deleted_at:
        return _serialize_note_read(db_note, current_user)

    now = time.time()
    db_note.deleted_at = None
    db_note.deleted_by_user_id = None
    db_note.updated_at = now
    db_note.version = max(int(db_note.version or 1), 1) + 1
    if int(db_note.weight or 0) >= 2:
        from backend.core.notes.anchor_category import register_anchor_as_category

        register_anchor_as_category(session, db_note)
    session.add(db_note)
    session.commit()
    session.refresh(db_note)
    _broadcast_note_resource_update(db_note)
    return _serialize_note_read(db_note, current_user)

# --- Edges ---

@router.get("/edges/", response_model=List[EdgeRead])
def read_edges(
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Retrieve all edges for the current user.
    """
    statement = select(NoteEdge).where(NoteEdge.user_id == current_user.id)
    edges = session.exec(statement).all()
    return [_serialize_note_edge(edge, session=session, user_id=current_user.id) for edge in edges]

@router.post("/edges/", response_model=EdgeRead)
def create_edge(
    edge: EdgeCreate,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Create a directed edge between two notes.
    Idempotent: If edge exists, return existing one (or update timestamp).
    """
    source = _get_accessible_note(edge.source_id, current_user, session)
    target = _get_accessible_note(edge.target_id, current_user, session)
    
    if not source or not target:
        raise HTTPException(status_code=404, detail="Source or Target node not found")

    # Prevent self-loop if desired (optional)
    if str(source.id) == str(target.id):
        raise HTTPException(status_code=400, detail="Self-loops are not allowed")

    source_ref = note_edge_ref(source)
    target_ref = note_edge_ref(target)
    source_refs = note_ref_aliases(source)
    target_refs = note_ref_aliases(target)

    # Check if edge already exists
    statement = select(NoteEdge).where(
        NoteEdge.user_id == current_user.id,
        NoteEdge.source_id.in_(source_refs),
        NoteEdge.target_id.in_(target_refs),
    )
    existing_edge = session.exec(statement).first()
    
    if existing_edge:
        changed = False
        if existing_edge.source_id != source_ref or existing_edge.target_id != target_ref:
            existing_edge.source_id = source_ref
            existing_edge.target_id = target_ref
            changed = True
        # Idempotent: Return existing edge
        # Optionally update label if provided
        if edge.label is not None and edge.label != existing_edge.label:
            existing_edge.label = edge.label
            changed = True
        if changed:
            session.add(existing_edge)
            session.commit()
            session.refresh(existing_edge)
        return _serialize_note_edge(existing_edge, session=session, user_id=current_user.id)

    db_edge = NoteEdge(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        source_id=source_ref,
        target_id=target_ref,
        label=edge.label,
        created_at=time.time()
    )
    session.add(db_edge)
    session.commit()
    session.refresh(db_edge)
    return _serialize_note_edge(db_edge, session=session, user_id=current_user.id)

@router.delete("/edges/")
def delete_edge_by_nodes(
    source: str,
    target: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Delete an edge by source and target IDs.
    Robust: If edge doesn't exist, return success anyway (idempotent delete).
    """
    source_note = _get_accessible_note(source, current_user, session)
    target_note = _get_accessible_note(target, current_user, session)
    source_refs = note_ref_aliases(source_note) if source_note is not None else {str(source)}
    target_refs = note_ref_aliases(target_note) if target_note is not None else {str(target)}
    statement = select(NoteEdge).where(
        NoteEdge.user_id == current_user.id,
        NoteEdge.source_id.in_(source_refs),
        NoteEdge.target_id.in_(target_refs),
    )
    db_edges = session.exec(statement).all()
    
    if not db_edges:
        # Already deleted or never existed, return success
        return {"ok": True, "message": "Edge not found, treated as deleted"}
    
    for edge in db_edges:
        session.delete(edge)
    
    session.commit()
    return {"ok": True}

@router.delete("/edges/{edge_id}")
def delete_edge(
    edge_id: str,
    current_user: User = Depends(get_current_active_or_guest_notes_user),
    session: Session = Depends(get_session)
):
    """
    Delete an edge by ID.
    Robust: If edge doesn't exist, return success.
    """
    statement = select(NoteEdge).where(NoteEdge.id == edge_id, NoteEdge.user_id == current_user.id)
    db_edge = session.exec(statement).first()
    if not db_edge:
        # Robustness: Don't error on missing delete target
        return {"ok": True, "message": "Edge not found, treated as deleted"}
    
    session.delete(db_edge)
    session.commit()
    return {"ok": True}
