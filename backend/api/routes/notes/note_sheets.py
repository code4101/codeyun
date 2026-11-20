from __future__ import annotations
from backend.core.settings import ROOT_DIR as CODEYUN_ROOT

# Legacy names remain aliases of their domain-owned implementations.
from backend.core.notes.sheet_access import (
    ATTENDANCE_WJX_DATA_OWNER_KEY,
    ATTENDANCE_WJX_DATA_OWNER_TYPE,
    ATTENDANCE_WJX_DATA_PUBLIC_EDITABLE_COLUMN_INDEXES,
    ATTENDANCE_WJX_DATA_SHEET_KEY,
    NoteSheetAccessCapabilities,
    NoteSheetResourceAccess,
    RESOURCE_ACCESS_ROLE_RANK,
    RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
    RESOURCE_ACCESS_SUBJECT_USER,
    RESOURCE_TYPE_SHEET,
    RESOURCE_TYPE_WORKBOOK,
    _active_sheet_condition,
    _active_workbook_condition,
    _apply_sheet_specific_access_capabilities,
    _build_resource_access,
    _build_resource_subject_key,
    _current_user_subject_keys,
    _fetch_resource_grants,
    _get_note_sheet_or_404,
    _get_sheet_by_numeric_id_or_404,
    _get_workbook_by_numeric_id_or_404,
    _get_workbooks_for_sheet,
    _highest_resource_role,
    _is_attendance_wjx_data_sheet,
    _is_sheet_resource_principal,
    _is_superuser_or_user_id,
    _is_workbook_resource_principal,
    _normalize_resource_role,
    _record_note_sheet_timing,
    _require_resource_access,
    _require_sheet_numeric_id,
    _require_workbook_numeric_id,
    _resolve_sheet_resource_access,
    _resolve_subject_grant_role,
    _resolve_workbook_resource_access,
    _resource_role_allows,
    _sheet_owner_key_user_id,
    _sheet_resource_id,
    _workbook_resource_id,
)

from backend.core.notes.sheet_events import (
    _broadcast_sheet_resource_update,
    _sheet_resource_update_room,
)

from backend.core.notes.sheet_defined_names import (
    NOTE_SHEET_WORKBOOK_DEFINED_NAMES_SETTING_PREFIX,
    NoteSheetDefinedNameItem,
    R1C1_REFERENCE_RE,
    _build_sheet_defined_names_context,
    _defined_name_literal_value,
    _get_effective_defined_name_literal,
    _get_sheet_defined_names,
    _get_workbook_defined_names,
    _is_attendance_zen_stage_context,
    _is_defined_name_valid,
    _merge_effective_defined_names,
    _normalize_attendance_refund_defined_names_for_context,
    _normalize_defined_name_formula,
    _normalize_defined_names,
    _normalize_zen_stage_refund_name_formula,
    _workbook_defined_names_setting_key,
)

from backend.core.attendance.sheet_normalization import (
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_NOTE,
    NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND,
    _apply_course_attendance_header_links_for_response,
    _apply_registration_standard_order_column_visibility,
    _apply_registration_standard_user_id_column_styles,
    _attendance_clockin_rules_by_column,
    _attendance_incentive_policy_disabled,
    _attendance_row_has_identity_payload,
    _attendance_video_progress_column_indexes,
    _build_attendance_clockin_refund_formula,
    _build_attendance_completed_video_formula,
    _build_attendance_current_refund_formula,
    _build_attendance_dual_clockin_refund_formula,
    _build_attendance_refund_config_formula,
    _build_attendance_total_refund_formula,
    _build_attendance_zen_guest_formula,
    _extract_attendance_clockin_refund_period_reference,
    _find_attendance_standard_order_amount,
    _format_registration_match_cell,
    _formula_row_ranges,
    _is_attendance_clockin_count_column,
    _is_attendance_video_progress_column,
    _is_legacy_nianzhu_zen_guest_formula,
    _is_registration_append_sheet,
    _is_registration_sheet,
    _normalize_attendance_current_refund_config_note,
    _normalize_attendance_current_refund_note,
    _normalize_attendance_dual_clockin_refund_formulas,
    _normalize_attendance_dual_clockin_refund_formulas_persisted,
    _normalize_attendance_managed_refund_formulas,
    _normalize_attendance_managed_refund_formulas_persisted,
    _normalize_attendance_refund_config_row,
    _normalize_registration_sheet_header_document,
    _normalize_registration_sheet_header_persisted,
    _parse_number_sort_value,
    _set_document_entity_cell_value,
)

from backend.core.attendance.sheet_browser import (
    NOTE_SHEET_CLOCKIN_LINK_DETECTION_TIMEOUT_SECONDS,
    NOTE_SHEET_REGISTRATION_USER_BROWSER_DEVICE_NAME,
    NOTE_SHEET_REGISTRATION_USER_BROWSER_TIMEOUT_SECONDS,
    _build_remote_device_headers,
    _clockin_link_detection_timeout_seconds,
    _detect_clockin_links_with_attendance_browser,
    _detect_clockin_links_with_remote_python_run,
    _lookup_registration_orders_with_attendance_browser,
    _lookup_registration_users_with_attendance_browser,
    _registration_user_browser_timeout_seconds,
    _resolve_registration_browser_device,
)

from backend.core.attendance.sheet_binding import (
    _bind_independent_attendance_document,
    _replace_independent_attendance_summary_document,
)

from backend.core.notes.sheet_serialization import (
    NoteSheetDetailResponse,
    NoteSheetSummaryResponse,
    WorkbookRefItem,
    _get_parent_workbook_id_for_sheet,
    _get_sheet_workbook_context,
    _list_parent_workbook_ids_for_sheet_ids,
    _list_workbook_refs_for_sheet_ids,
    _load_sheet_summaries_by_refs,
    _serialize_note_sheet_action_detail,
    _serialize_sheet_detail,
    _serialize_sheet_summary,
    _serialize_sheet_timestamp,
)

from backend.core.notes.sheet_document import (
    NATURAL_SORT_SPLIT_RE,
    NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_BACKGROUND,
    NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_TEXT,
    NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_WIDTH,
    _append_document_extra_columns_for_excel_import,
    _append_excel_import_extra_column_header,
    _delete_document_entity_data_rows,
    _find_column_index,
    _get_excel_import_field_row_index,
    _natural_sort_key,
    _new_sheet_row_id,
    _normalize_excel_import_extra_column_header,
    _normalize_import_record_key,
    _shift_cell_meta_rows_for_delete,
    _shift_merged_cell_rows_for_delete,
    _with_inline_cell_link,
)

from backend.core.attendance.registration_rows import (
    CHINESE_INTEGER_DIGITS,
    NOTE_SHEET_ATTENDANCE_FEEDBACK_TEXT,
    NOTE_SHEET_ATTENDANCE_FEEDBACK_URL,
    NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_BACKGROUND_COLORS,
    NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_END_COLUMNS,
    NOTE_SHEET_ATTENDANCE_INITIAL_ZERO_COLUMNS,
    NOTE_SHEET_ATTENDANCE_REGISTRATION_AUTHORITATIVE_COLUMNS,
    NOTE_SHEET_ATTENDANCE_SOURCE_OVERLAY_COLUMNS,
    NOTE_SHEET_ATTENDANCE_TRAILING_META_COLUMNS,
    NOTE_SHEET_CELL_ACTION_ATTENDANCE_EXPORT,
    NOTE_SHEET_CELL_ACTION_SHEET_EXPORT,
    NOTE_SHEET_INLINE_LINK_STYLE,
    REGISTRATION_GROUP_SEQUENCE_RE,
    _apply_attendance_group_identity_backgrounds,
    _apply_attendance_template_cell_meta,
    _attendance_cell_meta_template_column_limit,
    _attendance_group_background_key,
    _attendance_group_color_for_key,
    _attendance_group_identity_end_column_index,
    _attendance_group_sequence_sort_key,
    _attendance_progress_style_column_range,
    _attendance_progress_style_start_column,
    _attendance_row_has_archived_cell_meta,
    _attendance_row_has_archived_entity_cell_meta,
    _attendance_row_has_empty_progress_cell_meta,
    _attendance_row_has_empty_progress_entity_cell_meta,
    _attendance_row_needs_registration_meta_repair,
    _build_attendance_row_from_registration,
    _build_attendance_row_from_template,
    _build_registration_match_summary,
    _cell_meta_has_archived_attendance_style,
    _cell_meta_has_style,
    _entity_cell_has_archived_attendance_style,
    _find_attendance_row_template_index,
    _find_registration_attendance_existing_index,
    _format_registration_attendance_submitted_at,
    _get_attendance_append_insert_index,
    _is_archived_registration_row,
    _is_refunded_registration_row,
    _merge_attendance_registration_defaults,
    _normalize_attendance_feedback_link,
    _order_attendance_rows_by_group_sequence,
    _parse_chinese_integer,
    _parse_registration_group_number,
    _parse_registration_group_sequence,
    _registration_attendance_row_identity,
    _registration_row_has_identity_payload,
    _registration_rows_have_group_scoped_sequences,
    _remove_attendance_row_entity_cell_styles,
    _remove_empty_attendance_identity_rows,
    _remove_withdrawn_registration_rows_from_attendance,
    _repair_attendance_group_column_configs,
    _repair_attendance_note_row_style,
    _repair_attendance_student_id_column_config,
    _repair_group_scoped_sequence_column_config,
    _set_cell_meta_background,
    _set_entity_cell_background,
    _set_header_grid_cell_inline_link,
    _sync_registration_rows_to_attendance_document,
)

from backend.core.attendance.registration_matching import (
    NOTE_SHEET_REGISTRATION_DEFAULT_SHOP_ID,
    NOTE_SHEET_REGISTRATION_ORDER_ACTION_OPTIONAL_COLUMNS,
    NOTE_SHEET_REGISTRATION_ORDER_COLUMNS,
    NOTE_SHEET_REGISTRATION_ORDER_LOOKUP_MODE,
    NOTE_SHEET_REGISTRATION_ORDER_OPTIONAL_COLUMNS,
    NOTE_SHEET_REGISTRATION_USER_LOOKUP_COLUMNS,
    NoteSheetRegistrationMatchResponse,
    _REGISTRATION_REFUND_AUDIT_NOTE_PREFIXES,
    _apply_registration_order_info_to_row,
    _clear_registration_order_lookup_error_value,
    _clear_registration_order_optional_refund_value,
    _count_registration_order_match_targets,
    _count_registration_user_match_targets,
    _derive_registration_order_month,
    _find_registration_column_indexes,
    _find_required_registration_column_indexes,
    _format_registration_attendance_sync_message,
    _format_registration_composite_update_message,
    _format_registration_match_clause,
    _format_registration_order_match_message,
    _format_registration_refund_audit_note,
    _format_registration_user_match_message,
    _get_registration_course_name,
    _get_workbook_sheet_by_key_or_title,
    _is_valid_registration_user_id,
    _load_attendance_order_lookup_provider,
    _load_attendance_user_lookup_provider,
    _normalize_registration_order_lookup_mode,
    _normalize_registration_order_month_cell,
    _normalize_registration_order_month_value,
    _order_info_has_fill_values,
    _registration_order_amount_from_row_or_info,
    _registration_order_lookup_id,
    _registration_refunded_amount_from_row_or_info,
    _registration_row_has_completed_refund_remark,
    _registration_row_needs_refund_payment_audit,
    _resolve_registration_attendance_sheet,
    _resolve_registration_shop_id,
    _run_independent_registration_background,
    _run_registration_composite_update_background,
    _run_registration_match_action,
    _run_registration_order_match_background,
    _run_registration_user_match_background,
    _save_registration_match_row,
    _set_registration_refund_audit_note,
    _update_registration_order_match_document,
    _update_registration_user_match_document,
)

from backend.core.attendance.clockin_detection import (
    _apply_clockin_link_detection_results,
    _clockin_config_column_indexes,
    _extract_clockin_detection_targets,
    _normalize_clockin_target_name,
    _run_clockin_link_detection_background,
)

from backend.core.attendance.sheet_questionnaire import (
    _attendance_questionnaire_sync_cache,
    _attendance_questionnaire_sync_cache_lock,
    _get_attendance_questionnaire_sync_signature,
    _is_attendance_questionnaire_data_sheet,
    _sync_attendance_questionnaire_course_links,
    _sync_attendance_questionnaire_entry_statuses,
    _sync_attendance_questionnaire_sheet_document,
    _sync_attendance_questionnaire_sheet_document_if_needed,
)

from backend.core.notes.sheet_read import (
    MAX_NOTE_SHEET_PAGE_SIZE,
    _build_note_sheet_detail_payload,
    _build_paged_document,
    _ensure_sheet_document_identity,
    _ensure_sheet_document_identity_persisted,
    _get_document_pagination_settings,
    _get_normalized_document_pagination_settings,
    _normalize_page_size,
    _normalize_sheet_identity_list,
    _prewarm_default_sheet_page_snapshot,
    _sheet_identity_list_is_complete,
    _slice_paged_document_row_metadata,
    backfill_default_sheet_page_snapshots,
)

from backend.core.notes.sheet_formulas import (
    FORMULA_CELL_REFERENCE_ONLY_RE,
    FORMULA_DEFINED_NAME_CACHE_KEY,
    _build_table_text_grid,
    _evaluate_formula_arithmetic,
    _evaluate_formula_comparison,
    _evaluate_table_formula_expr,
    _evaluate_table_formula_text_value,
    _format_formula_number,
    _get_formula_defined_name_cache,
    _get_formula_grid_cell,
    _get_formula_grid_range,
    _parse_formula_function,
    _parse_formula_string_literal,
    _parse_table_formula_cell_reference,
    _parse_table_formula_range_reference,
    _split_formula_args,
    _split_formula_top_level,
    _split_formula_top_level_operators,
    _strip_formula_outer_parentheses,
)

from backend.core.attendance.workbook_registry import run_attendance_summary_template_job
from backend.core.attendance.sheet_job_state import (
    NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
    NOTE_SHEET_REGISTRATION_BACKGROUND_ACTIONS,
    _REGISTRATION_MATCH_RUN_LOCK,
    _REGISTRATION_MATCH_RUNS,
    _REGISTRATION_MATCH_ACTIVE_BY_KEY,
    _REGISTRATION_MATCH_TERMINAL_STATUSES,
    _REGISTRATION_MATCH_ACTIVE_STATUSES,
    _CLOCKIN_LINK_DETECTION_RUN_LOCK,
    _CLOCKIN_LINK_DETECTION_RUNS,
    _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET,
    _CLOCKIN_LINK_DETECTION_TERMINAL_STATUSES,
    _CLOCKIN_LINK_DETECTION_ACTIVE_STATUSES,
    _note_sheet_run_state_path,
    _read_note_sheet_run_state,
    _write_note_sheet_run_state,
    _list_note_sheet_run_states,
    _registration_match_run_key,
    _is_registration_match_run_active,
    get_registration_match_run_snapshot as _get_registration_match_run_snapshot,
    get_active_registration_match_run_snapshot as _get_active_registration_match_run_snapshot,
    get_conflicting_registration_match_runs as _get_conflicting_registration_match_runs,
    update_registration_match_run as _update_registration_match_run,
    request_cancel_registration_match_run as _request_cancel_registration_match_run,
    is_registration_match_run_current as _is_registration_match_run_current,
    finish_registration_match_run as _finish_registration_match_run,
    _is_clockin_link_detection_run_active,
    get_clockin_link_detection_run_snapshot as _get_clockin_link_detection_run_snapshot,
    get_active_clockin_link_detection_run_snapshot as _get_active_clockin_link_detection_run_snapshot,
    update_clockin_link_detection_run as _update_clockin_link_detection_run,
    request_cancel_clockin_link_detection_run as _request_cancel_clockin_link_detection_run,
    is_clockin_link_detection_run_current as _is_clockin_link_detection_run_current,
    finish_clockin_link_detection_run as _finish_clockin_link_detection_run,
)


# Cache ownership is shared; these aliases preserve existing imports and callers.
from backend.core.notes.sheet_page_cache import (
    NOTE_SHEET_DOCUMENT_JSON_CACHE_TTL_SECONDS,
    NOTE_SHEET_DOCUMENT_JSON_CACHE_MAX_ITEMS,
    NOTE_SHEET_PAGE_SNAPSHOT_MAX_ITEMS_PER_SHEET,
    _NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK,
    _NOTE_SHEET_DOCUMENT_JSON_CACHE,
    NoteSheetPaginationResponse,
    _sheet_document_json_cache_key,
    get_cached_sheet_document_json as _get_cached_sheet_document_json,
    _sheet_page_snapshot_page_size_key,
    _sheet_page_snapshot_paginate_key,
    _sheet_page_snapshot_workbook_id,
    is_sheet_page_snapshot_enabled as _is_sheet_page_snapshot_enabled,
    invalidate_sheet_page_snapshots as _invalidate_sheet_page_snapshots,
    _prune_sheet_page_snapshots,
    get_sheet_page_snapshot as _get_sheet_page_snapshot,
    store_sheet_page_snapshot as _store_sheet_page_snapshot,
)

# Shared implementations; this module retains legacy helper import names.
from backend.core.notes.sheet_document import (
    DEFAULT_NOTE_SHEET_COLUMNS,
    DEFAULT_NOTE_SHEET_PAGE_SIZE,
    _apply_formula_reference_column_case,
    _canonicalize_sheet_document_links,
    _coerce_formula_number,
    _create_default_sheet_document,
    _delete_cell_from_grid_row,
    _delete_columns_from_header_groups,
    delete_document_column as _delete_document_column,
    _excel_column_index,
    excel_column_label as _excel_column_label,
    _extract_cell_value,
    _extract_document_entity_cells,
    _extract_document_entity_columns,
    _extract_document_entity_rows,
    _extract_document_grid_rows,
    extract_document_rows as _extract_document_rows,
    _get_column_index,
    _get_document_entity_column_id,
    _get_document_entity_row_id,
    _get_formula_reference_row_offset,
    _insert_cell_into_grid_row,
    _insert_columns_into_header_groups,
    insert_document_column as _insert_document_column,
    is_formula_expression as _is_formula_expression,
    _new_sheet_column_id,
    normalize_document_columns as _normalize_document_columns,
    normalize_document_data_start_row as _normalize_document_data_start_row,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    _parse_cell_meta_key,
    _remap_cell_meta_rows,
    _remap_document_entity_data_rows,
    _remap_formula_cell_references,
    _remap_formula_value_references,
    _remap_row_formula_cell_references,
    replace_document_data_rows as _replace_document_data_rows,
    _serial_to_date_parts,
    _set_entity_cell_style,
    _set_row_cell_value,
    _shift_cell_meta_columns_for_delete,
    _shift_cell_meta_columns_for_insert,
    _shift_merged_cell_columns_for_delete,
    _shift_merged_cell_columns_for_insert,
    _strip_legacy_text_prefix,
    _uses_sheet_formula_reference_origin,
)

from backend.core.attendance.sheet_projection import (
    NOTE_SHEET_REGISTRATION_ACTIVE_GROUP,
    NOTE_SHEET_REGISTRATION_ACTIVE_STATUS,
    NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND,
    NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT,
    NOTE_SHEET_REGISTRATION_FROZEN_GROUP,
    NOTE_SHEET_REGISTRATION_FROZEN_STATUS,
    _add_registration_months,
    _apply_attendance_archived_row_styles,
    _apply_attendance_tracking_values_to_row,
    _attendance_dynamic_group_sort_key,
    _format_registration_tracking_date,
    _format_registration_tracking_datetime,
    _is_archived_attendance_row,
    _is_attendance_tracking_sheet,
    _is_registration_archived_style,
    order_attendance_rows_by_dynamic_expiration as _order_attendance_rows_by_dynamic_expiration,
    _parse_attendance_registration_datetime,
    _parse_registration_submitted_at_datetime,
    _place_attendance_summary_row,
    _registration_cutoff_date,
    _remove_entity_cell_archived_style,
    reopen_attendance_summary_row as _reopen_attendance_summary_row,
    set_attendance_summary_row_completed as _set_attendance_summary_row_completed,
)

from backend.core.attendance.registration_detection import (
    NoteSheetRegistrationUserIdDetectionCandidate,
    append_registration_detection_note as _append_registration_detection_note,
    build_registration_user_id_detection_candidates as _build_registration_user_id_detection_candidates,
    _candidate_progress_total,
    collect_registration_course_user_progress as _collect_registration_course_user_progress,
    _document_dict_rows_for_detection,
    _make_registration_detection_candidate,
    _merge_registration_detection_candidates,
    _normalize_detection_label,
    _normalize_detection_phone,
    _query_registration_detection_user_ids_by_names,
    _query_registration_detection_user_ids_by_phone,
    _registration_detection_student_label_variants,
)


from starlette.concurrency import run_in_threadpool

import contextlib
from copy import deepcopy
from datetime import date, datetime, timedelta
import io
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import re
import unicodedata
import uuid
import anyio
from math import ceil, floor, isfinite
from typing import Any, Literal, Optional
from urllib.parse import quote

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, update
from sqlalchemy.orm import attributes, load_only
from sqlmodel import Session, delete, func, select

from backend.core.ai.app_config import (
    AI_APP_NOTE_SHEET_CLOCKIN_LINK_DETECTION,
    AI_APP_NOTE_SHEET_EXCEL_IMPORT,
    resolve_ai_app_runtime_config,
)
from backend.core.ai.chat import OllamaClientError, chat_with_provider
from backend.core.access.auth import (
    extract_api_token,
    get_current_active_user,
    get_optional_current_user_from_token,
    validate_api_token_value,
)
from backend.core.runtime.websocket_connections import manager as ws_manager
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

ensure_attendance_engine_importable()
from xlsln.kq5034.engine.summary_rows import realign_summary_entity_rows
from xlsln.kq5034.engine.monthly_template_rules import (
    _strip_course_runtime_header_links,
    _attendance_lesson_number_from_text,
    A1_CELL_REFERENCE_RE,
    ATTENDANCE_FIELD_BINDINGS,
    ATTENDANCE_FIELD_LEGACY_FALLBACKS,
    ATTENDANCE_TEMPLATE_COURSE_TEXT_RE,
    ATTENDANCE_TEMPLATE_LEADING_DATE_RE,
    ATTENDANCE_TEMPLATE_MONTHLY_SOURCE_COURSES,
    ATTENDANCE_TEMPLATE_ZEN_PERIOD_RE,
    ATTENDANCE_ZERO_REGISTRATION_FEE_START_DATE,
    CELL_OFFSET_FORMULA_RE,
    DATE_PARSE_FORMULA_RE,
    EXCEL_DATE_UNIX_EPOCH_SERIAL,
    FORMULA_CELL_REFERENCE_RE,
    FORMULA_PUNCTUATION_TRANSLATION,
    NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME,
    NOTE_SHEET_DEFINED_NAMES_KEY,
    NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN,
    NOTE_SHEET_REGISTRATION_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS,
    NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN,
    NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN,
    NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN,
    NOTE_SHEET_REGISTRATION_TEMPLATE_BASE_COLUMNS,
    NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
    NOTE_SHEET_TEMPLATE_RUNTIME_DERIVED_COLUMNS,
    NoteSheetAttendanceTemplateActionItem,
    _adapt_course_template_defined_names,
    _adapt_course_template_header_dates,
    _attendance_course_slug,
    _attendance_row_has_completion,
    _attendance_template_row_exists,
    _build_inserted_attendance_template_row,
    _cell_without_inline_link,
    _clean_registration_template_import_source_columns,
    _clean_template_runtime_derived_columns,
    _clear_template_document_data_area,
    _clone_sheet_document_json,
    _coerce_attendance_date,
    _date_parts_to_serial,
    _derive_attendance_course_owner_key,
    _derive_attendance_template_text,
    _evaluate_formula_sort_value,
    _extract_attendance_row_start_date,
    _filter_entity_model_for_document_row_prefix,
    _find_attendance_column_index,
    _find_attendance_template_source_row,
    _format_attendance_course_date,
    _format_attendance_date_serial,
    _generate_attendance_course_templates,
    _get_attendance_course_name_from_row,
    _get_attendance_template_course_run_bucket,
    _get_attendance_template_insert_index,
    _get_attendance_template_item_run_bucket,
    _get_attendance_template_row_run_bucket,
    _get_next_month_first_day,
    _increment_attendance_template_edition,
    _is_attendance_zen_course_type,
    _is_template_runtime_derived_column_context,
    _normalize_formula_for_sort,
    _normalize_two_digit_year,
    _order_active_attendance_summary_rows,
    _parse_attendance_course_owner_key_date,
    _parse_attendance_date_text,
    _parse_attendance_template_course,
    _parse_compact_date_serial,
    _parse_date_sort_value,
    _parse_formula_cell_reference,
    _remap_existing_rows_for_insert,
    _reset_course_template_runtime_header_values,
    _resolve_formula_reference_value,
    _set_cell_display_value_preserving_link,
    _shift_cell_meta_rows_for_insert,
    _shift_chinese_month_day_cell,
    _shift_chinese_month_day_text,
    _shift_date_function_text,
    _shift_formula_cell_references,
    _shift_formula_value_references,
    _should_strip_attendance_template_date_prefix,
    _sync_header_grid_rows_from_entity_cells,
    _unquote_formula_string,
)

from backend.core.attendance.service import (
    get_attendance_course_data_flow_config,
    get_attendance_course_data_step_effective_device_entry_id,
    get_attendance_service_extra_config,
    get_or_create_attendance_service_config,
)
from backend.core.attendance.behavior_tree_service import (
    get_attendance_project_root,
    get_xlproject_root,
)
from backend.core.attendance.progress_style import (
    parse_compact_refund_rules,
    parse_threshold_refund_rules,
)
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.core.notes.sheet_access import (
    ensure_attendance_sheet_anonymous_viewer,
    is_generated_attendance_sheet,
)
from backend.core.notes import sheet_inline_links as note_sheet_inline_links
from backend.core.settings import get_settings
from backend.core.jobs.local_runtime import request_local_job_cancel, submit_local_job
from backend.db import engine, get_session
from backend.models import (
    AppSetting,
    ResourceAccessGrant,
    SheetDocument,
    SheetPageSnapshot,
    User,
    UserDevice,
    WorkbookDocument,
    WorkbookSheetLink,
)
from backend.core.resources.identity import (
    RESOURCE_TYPE_SHEET,
    RESOURCE_TYPE_WORKBOOK,
    ensure_resource_identity,
)
from backend.core.resources.sheet_identity import allocate_new_sheet_identity, allocate_new_workbook_identity
from backend.core.resources.sheet_refs import (
    load_sheets_by_refs,
    load_workbooks_by_refs,
    sheet_public_id,
    sheet_ref_aliases,
    workbook_public_id,
    workbook_ref_aliases,
)


router = APIRouter()

NOTE_SHEET_EXCEL_IMPORT_PROVIDER_ID = 'cc'
NOTE_SHEET_EXCEL_IMPORT_MODEL = ''
NOTE_SHEET_EXCEL_IMPORT_TIMEOUT_SECONDS = 900
NOTE_SHEET_EXCEL_IMPORT_MAX_ATTEMPTS = 3
NOTE_SHEET_EXCEL_IMPORT_RETRY_DELAY_SECONDS = 1.0
NOTE_SHEET_EXCEL_IMPORT_MAX_BYTES = 12 * 1024 * 1024
NOTE_SHEET_EXCEL_IMPORT_MAX_SHEETS = 12
NOTE_SHEET_EXCEL_IMPORT_MAX_ROWS_PER_SHEET = 600
NOTE_SHEET_EXCEL_IMPORT_MAX_COLS_PER_SHEET = 60
NOTE_SHEET_EXCEL_IMPORT_MAX_NONEMPTY_ROWS = 900
NOTE_SHEET_CELL_ACTION_EXCEL_IMPORT_RESET = "excel_import_reset"
NOTE_SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT = "clockin_link_detect"
NOTE_SHEET_ATTENDANCE_REFUND_FAQ_TEXT = "考勤返款常见问题解答"
NOTE_SHEET_ATTENDANCE_REFUND_FAQ_URL = "https://kdocs.cn/l/cmMznDf1i3ye"
NOTE_SHEET_ATTENDANCE_REFUND_FAQ_LINK_STYLE = {"text_color": "#FF0000", "underline": True}
NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_UI_HIDDEN_META_KEY = "public_finance_ui_hidden"
NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_COLUMNS = (
    "视频应返款",
    "打卡应返款",
    "总应返款",
    "已返款",
    "订单金额",
    "当前应返款",
)
NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_GROUP_TEXT = "学习完成情况"
NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_NOTE = "完成视频数按各课视频完成标准累计。"
NOTE_SHEET_ATTENDANCE_PUBLIC_CLOCKIN_NOTE = "按课程规则累计有效打卡次数。"
NOTE_SHEET_EXCEL_IMPORT_ACTION_TOKENS = ("导入excel", "导入Excel", "导入EXCEL")
NOTE_SHEET_REGISTRATION_REFUNDED_NOTE = "仅看数据库已有情况，如果需要实时性需要用订单工具"
NOTE_SHEET_REGISTRATION_BASE_COLUMN_WIDTHS = {
    "分组": 88,
    "序号": 88,
    "备注": 177,
    NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN: 88,
    NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN: 138,
    "姓名": 88,
    "微信昵称": 109,
    "手机号": 118,
    "错误手机号": 99,
    "微信支付订单号": 250,
    "订单日期": 88,
    "商户订单号": 181,
    "订单金额": 88,
    "用户ID": 105,
    "匹配得分": 88,
    "参考信息": 88,
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN: 138,
}
NOTE_SHEET_LEGACY_TEXT_PREFIX_STRIP_COLUMNS = {"微信支付订单号", "商户订单号", "手机号", "错误手机号", "微信号"}
NOTE_SHEET_REGISTRATION_USER_BROWSER_FALLBACK_DEFAULT = True
NOTE_SHEET_CLOCKIN_LINK_DETECTION_PROVIDER_ID = 'cc'
NOTE_SHEET_CLOCKIN_LINK_DETECTION_MODEL = ''
NOTE_SHEET_PERF_LOG_MAX_ENTRIES_PER_BATCH = 200
NOTE_SHEET_PERF_LOG_DIRNAME = "debug"
NOTE_SHEET_PERF_LOG_FILENAME = "note-sheet-perf.jsonl"
RESOURCE_ACCESS_ROLES = ("deny", "viewer", "editor", "manager")
ATTENDANCE_SUMMARY_WORKBOOK_ID = 2
ATTENDANCE_SUMMARY_SHEET_ID = 4
ATTENDANCE_TEMPLATE_ODD_MONTH_SOURCE_COURSES = ("梵呗初阶",)
ATTENDANCE_TEMPLATE_EVEN_MONTH_SOURCE_COURSES = ("梵呗增益",)
ATTENDANCE_TEMPLATE_FANBEI_SOURCE_COURSES = (
    *ATTENDANCE_TEMPLATE_ODD_MONTH_SOURCE_COURSES,
    *ATTENDANCE_TEMPLATE_EVEN_MONTH_SOURCE_COURSES,
)
ATTENDANCE_TEMPLATE_FANBEI_START_DAY = 9
_note_sheet_perf_log_lock = threading.Lock()
COURSE_WORKBOOK_SHEET_ORDER = {
    "attendance": 10,
    "registration": 20,
    "video_config": 30,
    "video_data": 40,
    "clockin_config": 50,
    "clockin_data": 60,
}
ATTENDANCE_COURSE_SCRIPT_DIR_DEFAULT = get_attendance_project_root() / "courses"
ATTENDANCE_COURSE_SCRIPT_DIR = Path(
    os.environ.get(
        "CODEYUN_KQ5034_COURSES_DIR",
        os.fspath(ATTENDANCE_COURSE_SCRIPT_DIR_DEFAULT),
    )
)
ATTENDANCE_KQ5034_REPO_DIR = Path(
    os.environ.get(
        "CODEYUN_KQ5034_REPO_DIR",
        os.fspath(get_attendance_project_root()),
    )
)
ATTENDANCE_XLPROJECT_SRC_DIR = Path(
    os.environ.get(
        "CODEYUN_XLPROJECT_SRC_DIR",
        os.fspath(get_xlproject_root() / "src"),
    )
)
ATTENDANCE_COURSE_SCRIPT_STEM_RE = re.compile(r"^d(?P<date>\d{6})(?P<body>.+)$")
ATTENDANCE_COURSE_SCRIPT_INIT_TOKEN_RE = re.compile(
    r"(super\(\).__init__\(\s*[^,]+,\s*(?:XlPath|XPath)\(__file__\)\.stem\s*,\s*)"
    r"(?P<quote>['\"])(?P<token>[^'\"]+)(?P=quote)",
    re.DOTALL,
)
ATTENDANCE_COURSE_SCRIPT_CODEYUN_ATTENDANCE_REF_RE = re.compile(
    r"attendance\s*=\s*CodeYunSheetRef\(\s*"
    r"(?P<workbook_id>\d+)\s*,\s*"
    r"(?P<sheet_id>\d+)\s*,\s*"
    r"(?P<quote>['\"])考勤表(?P=quote)\s*"
    r"\)",
    re.DOTALL,
)
ATTENDANCE_COURSE_SCRIPT_KDOCS_TOKEN_RE = re.compile(r"kdocs\.cn/l/(?P<token>[A-Za-z0-9]+)")
ATTENDANCE_COURSE_EDITION_RE = re.compile(r"第\s*(?P<edition>\d+)\s*届")
ATTENDANCE_COURSE_SCRIPT_PRODUCT_NAME_RE = re.compile(
    r"(?P<prefix>课程商品名\s*=\s*)(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
)
ATTENDANCE_COURSE_SCRIPT_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
ATTENDANCE_COURSE_SCRIPT_FILE_EXTENSION_RE = re.compile(
    r"\.(?:xlsx|xlsm|xlsb|xls|et|ett|csv|py)$",
    re.IGNORECASE,
)
NOTE_SHEET_EXCEL_IMPORT_SYSTEM_PROMPT = """你是 CodeYun 星云表格的 Excel 导入标准化代理。

你的任务是把用户上传的 Excel 工作簿标准化为当前目标 sheet 的数据行。你只做数据抽取和字段映射，不修改文件，不调用外部系统。

硬性要求：
- 最终只输出一个 JSON 对象，不要输出 Markdown 代码块或解释性正文。
- 返回的 rows 只包含真实业务数据行，不包含目标 sheet 里已有的按钮行、说明行或字段表头。
- 不确定的字段留空字符串，不要编造。
- 保持源表中真实记录的顺序。
- 所有单元格值都用字符串表示。

报名表常见规则：
- 跳过标题、二维码、空行、分组标题、说明文字、统计行、日志批阅师资名单等非报名记录，除非用户补充说明明确要求导入。
- 如果源表用“1组/2组/第1组”等行表示分组，把该分组填入后续报名记录的“分组”字段，直到遇到下一组。
- 姓名、微信昵称、手机号/手机、微信号、交易单号/微信支付订单号、订单日期、商户订单号、订单金额、退款状态、用户ID 等同义字段要映射到目标列。
- 区分两类订单字段：“微信支付订单号/交易单号/支付订单号”通常是微信支付交易单号，常见为 420... 等长数字；“商户订单号/商户单号/订单号”通常是商户侧订单号，常见为 MA... 等商户前缀。源表只有“订单号”且值是 MA... 时，必须映射到“商户订单号”，不要放入“微信支付订单号”。
- 手机号、订单号、微信号必须按文本保留；不要转成科学计数法，不要自行补全未知位。
- 不要给手机号、订单号、微信号添加用于 Excel 文本识别的反引号、单引号等前缀字符。
- 遇到“海外/国外/国际学员/时差”信息，无论源表是单独字段还是写在备注里，都映射到目标“海外”列；目标值输出“是”，不要写进“备注”。
- “备注”只用于源表明确表达退课、退款、人工备注等当前报名表备注语义的信息；不要把纯“海外/国际学员/时差”当作备注。
- “参考信息”是目标表人工备用字段；除非用户补充说明明确要求，否则不要自动导入到“参考信息”。
- 如果源表存在目标表没有的真实业务字段，放入 extra_columns，并在每行对象里用对应字段名保存值；常见如“选择促学金模式/自觉自律完成学修”归为“促学金模式”，“微信号”在目标表没有专门列时归为“微信号”。
- 如果目标表同时有标准列和源表同名扩展列，例如“微信昵称”和“微信昵称（必填）”、“姓名”和“真实姓名（必填）”，不要只按列名机械映射；要结合具体内容判断哪一个才是用户真实填写的字段。
- “微信昵称”这类字段要优先选择像人类昵称、中文名、英文名、常用网名的内容；不要选择明显是系统生成的数字字母代码、用户 id、提交者账号、openid/unionid 风格字符串、随机 token 或机器标识。
- 如果一个字段名更接近目标列但内容明显是系统代码，另一个字段名略有后缀但内容像真实昵称，应把真实昵称填入目标“微信昵称”，并按需保留源字段列。
- “序号”在报名表里也是考勤表“学号”。如果源表已给出 1_02、2_17、1组02号 等组内学号，必须保留为“组号_两位组内号”的形式，例如 1_02。
- 如果源表按分组独立编号（每个组都从 1 重新开始，或跨组出现重复序号），必须结合“分组”生成“组号_两位组内号”，例如“一组 + 2”写成 1_02，“二组 + 1”写成 2_01。
- 如果源表序号本身是全局唯一流水号，并且没有组内重号或重置迹象，才保留全局序号。
- 无法判断是组内编号还是全局编号时，保持源表可见语义，不要为了凑格式而编造分组前缀；完全缺失序号时再按源记录顺序从 1 开始。
- 当工作簿同时包含完整总名单、旧分组页、班委页、辅助核对页或统计页时，只能选择完整总名单作为学员身份权威来源；其它页只允许为总名单中已存在的同一人补充字段，禁止把多张表做人员并集。
- 组长、副组长、班委、助教、老师、日志批阅师等管理人员不等于报名学员。仅出现在管理/辅助页、未出现在权威学员名单中的人员不得导入；即使旧分组页给过学号，也不能据此覆盖最新总名单。
- 同一工作簿存在新旧名单时，优先采用名称或内容明确表示“最新/有更新”的完整名单；若无法唯一判断权威名单，必须在 warnings 中报告并停止扩张名单，不得把所有候选页合并后猜测。

返回 JSON 形状：
{
  "extra_columns": ["可选，目标表没有但源表需要保留的字段名"],
  "rows": [
    {"目标列名或 extra_columns 字段名": "标准化后的文本值"}
  ],
  "warnings": ["可选，导入风险或未能确定的信息"],
  "mapping_notes": ["可选，说明主要字段映射判断"]
}
"""
attendance_summary_scheduler = BackgroundScheduler()


class NoteSheetColumnOptionItemResponse(BaseModel):
    value: str
    label: str
    count: int


class NoteSheetColumnOptionsResponse(BaseModel):
    column_index: int
    header: str
    total_rows: int = 0
    options: list[NoteSheetColumnOptionItemResponse] = Field(default_factory=list)


class NoteSheetPerfLogRequest(BaseModel):
    session_id: str = ""
    url: str = ""
    user_agent: str = ""
    workbook_id: Optional[int] = None
    sheet_id: Optional[int] = None
    entries: list[dict[str, Any]] = Field(default_factory=list)


class NoteSheetPerfLogResponse(BaseModel):
    stored_count: int = 0
    path: str = ""


class AttendanceCourseUpdateDataRequest(BaseModel):
    course_type: Literal["fanbei", "nianzhu"]
    course_name: str
    include_frozen: bool = False


class AttendanceCourseUpdateDataResponse(BaseModel):
    step2: Any
    step3: dict[str, Any]


class NoteSheetPagePatchRequest(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=DEFAULT_NOTE_SHEET_PAGE_SIZE, ge=1, le=MAX_NOTE_SHEET_PAGE_SIZE)
    row_offset: int = Field(default=0, ge=0)
    loaded_row_count: int = Field(default=0, ge=0)
    row_indexes: list[int] = Field(default_factory=list)
    deleted_row_indexes: list[int] = Field(default_factory=list)


class NoteSheetCreateRequest(BaseModel):
    title: str = ""
    workbook_id: Optional[int] = None
    document_json: dict[str, Any] = Field(default_factory=dict)


class NoteSheetUpdateRequest(BaseModel):
    title: Optional[str] = None
    document_json: Optional[dict[str, Any]] = None
    base_version: int | None = Field(default=None, ge=1)
    page_patch: Optional[NoteSheetPagePatchRequest] = None


class NoteSheetQueryRequest(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int | None = Field(default=None, ge=1, le=MAX_NOTE_SHEET_PAGE_SIZE)
    paginate: bool | None = None
    include_workbook_context: bool = True
    column_filters: dict[str, Any] = Field(default_factory=dict)
    row_filter_programs: list[dict[str, Any]] = Field(default_factory=list)


class NoteSheetTableResponse(BaseModel):
    id: int
    workbook_id: int | None = None
    workbook_title: str = ""
    title: str
    version: int
    value_mode: Literal["text", "raw"] = "text"
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    data_start_row: int = 0
    field_row_index: int = 0
    grid_rows: list[list[Any]] = Field(default_factory=list)
    defined_name_values: dict[str, Any] = Field(default_factory=dict)


class NoteSheetTablePatchOperation(BaseModel):
    """One declarative table mutation inside an atomic patch request."""

    type: Literal["write_fields", "write_range", "set_cell", "set_note_cell"] = Field(default="write_fields", description="结构化写入方式")
    rows: list[dict[str, Any]] = Field(default_factory=list, description="write_fields 的字段行")
    values: list[list[Any]] = Field(default_factory=list, description="write_range 的二维值")
    fields: list[str] = Field(default_factory=list, description="write_fields 允许更新的字段")
    key_field: str = Field(default="", description="write_fields 匹配现有行的业务键")
    append_missing: bool = Field(default=False, description="write_fields 未匹配时是否追加")
    start_row_index: int | None = Field(default=None, ge=0, description="数据区起始行下标")
    start_sheet_row: int | None = Field(default=None, ge=1, description="可见表格起始行号")
    row_index: int | None = Field(default=None, ge=0, description="set_cell 的数据区行下标")
    sheet_row: int | None = Field(default=None, ge=1, description="set_cell/set_note_cell 的可见行号")
    column: str | int | None = Field(default=None, description="列名、A1 列字母或列下标")
    field: str = Field(default="", description="业务字段名")
    cell: str = Field(default="", description="write_range 的 A1 起点")
    value: Any = Field(default=None, description="set_cell/set_note_cell 的值")


class NoteSheetTablePatchRequest(BaseModel):
    """Apply one or more table operations against one optimistic version."""

    expected_version: int | None = Field(default=None, ge=1, description="可选并发版本；不一致返回 409")
    operations: list[NoteSheetTablePatchOperation] = Field(default_factory=list, description="按顺序在一个保存事务中执行的操作")


class NoteSheetTablePatchResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    table: NoteSheetTableResponse
    updated_cell_count: int = 0
    updated_row_count: int = 0


class NoteSheetCellPatchOperation(BaseModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    value: Any = None


class NoteSheetCellPatchRequest(BaseModel):
    base_version: int | None = Field(default=None, ge=1)
    operations: list[NoteSheetCellPatchOperation] = Field(default_factory=list)


class NoteSheetCellPatchResponse(BaseModel):
    sheet_id: int
    version: int
    updated_cell_count: int = 0


class NoteSheetPatchOperation(BaseModel):
    op: Literal[
        "set-cell-value",
        "set-cell-meta",
        "set-column-width",
        "set-column-hidden",
        "set-column-config",
        "merge-cells",
        "unmerge-cells",
        "insert-row",
        "delete-row",
        "insert-column",
        "delete-column",
        "move-row",
        "move-column",
    ]
    row_index: int | None = Field(default=None, ge=0)
    column_index: int | None = Field(default=None, ge=0)
    row: Any = None
    col: int | None = Field(default=None, ge=0)
    rowspan: int | None = Field(default=None, ge=1)
    colspan: int | None = Field(default=None, ge=1)
    row_id: str | None = None
    after_row_id: str | None = None
    column_id: str | None = None
    after_column_id: str | None = None
    column: Any = None
    value: Any = None
    expected_value: Any = None
    meta: dict[str, Any] | None = None
    expected_meta: dict[str, Any] | None = None
    width: int | float | None = None
    expected_width: int | float | None = None
    hidden: bool | None = None
    config: dict[str, Any] | None = None
    expected_config: dict[str, Any] | None = None


class NoteSheetPatchRequest(BaseModel):
    base_version: int = Field(ge=1)
    ops: list[NoteSheetPatchOperation] = Field(default_factory=list)
    mutation_id: str | None = Field(default=None, max_length=128)
    client_instance_id: str | None = Field(default=None, max_length=128)


class NoteSheetPatchResponse(BaseModel):
    sheet_id: int
    version: int
    applied_op_count: int = 0
    updated_cell_count: int = 0


class NoteSheetSortRequest(BaseModel):
    base_version: int | None = Field(default=None, ge=1)
    column_index: int = Field(ge=0)
    direction: Literal["asc", "desc"] = "asc"


class NoteSheetExcelImportResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    imported_count: int = 0
    preserved_row_count: int = 0
    skipped_duplicate_count: int = 0
    matched_existing_row_count: int = 0
    removed_existing_row_count: int = 0
    preserved_existing_cell_count: int = 0
    extra_columns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    mapping_notes: list[str] = Field(default_factory=list)


class NoteSheetRegistrationMatchRunRequest(BaseModel):
    action: Literal["registration_order_match", "registration_user_match", "registration_composite_update"]
    use_browser_fallback: bool | None = None
    force_restart: bool = False


class NoteSheetRegistrationMatchRunResponse(BaseModel):
    run_id: str = ""
    action: str
    sheet_id: int
    workbook_id: int | None = None
    status: Literal["idle", "pending", "running", "completed", "failed", "cancelled"] = "idle"
    phase: str = ""
    use_browser_fallback: bool = False
    already_running: bool = False
    cancel_requested: bool = False
    queued_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    total_count: int = 0
    processed_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    message: str = ""
    error_message: str | None = None
    sheet: NoteSheetDetailResponse | None = None


class NoteSheetRegistrationUserIdDetectionRequest(BaseModel):
    row_index: int = Field(ge=0)
    base_version: int | None = Field(default=None, ge=1)


class NoteSheetRegistrationUserIdDetectionResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    attendance_sheet: NoteSheetDetailResponse | None = None
    status: Literal["applied", "review", "skipped", "error"]
    applied: bool = False
    message: str = ""
    target_user_id: str = ""
    applied_to: Literal["用户ID", "关联用户ID", ""] = ""
    candidates: list[NoteSheetRegistrationUserIdDetectionCandidate] = Field(default_factory=list)
    rebuild_summary: dict[str, Any] | None = None
    error_message: str | None = None


class NoteSheetClockinLinkDetectionRunRequest(BaseModel):
    force_restart: bool = False
    provider_id: str = ""
    model: str = ""


class NoteSheetClockinLinkDetectionRunResponse(BaseModel):
    run_id: str = ""
    action: str = NOTE_SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT
    sheet_id: int
    workbook_id: int | None = None
    status: Literal["idle", "pending", "running", "completed", "failed", "cancelled"] = "idle"
    phase: str = ""
    already_running: bool = False
    cancel_requested: bool = False
    queued_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    total_count: int = 0
    processed_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    message: str = ""
    error_message: str | None = None
    provider_id: str = NOTE_SHEET_CLOCKIN_LINK_DETECTION_PROVIDER_ID
    model: str = NOTE_SHEET_CLOCKIN_LINK_DETECTION_MODEL
    results: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    sheet: NoteSheetDetailResponse | None = None


class NoteSheetAttendanceTemplateGenerationRequest(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    target_year: Optional[int] = Field(default=None, ge=1970, le=9999)
    target_month: Optional[int] = Field(default=None, ge=1, le=12)
    target_date: Optional[str] = None
    skip_course_types: list[str] = Field(default_factory=list)


class NoteSheetAttendanceCourseTemplateGenerationRequest(NoteSheetAttendanceTemplateGenerationRequest):
    row_index: Optional[int] = Field(default=None, ge=0)
    course_type: Optional[str] = None


class NoteSheetAttendanceTemplateGenerationResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    generated: list[NoteSheetAttendanceTemplateActionItem] = Field(default_factory=list)
    skipped: list[NoteSheetAttendanceTemplateActionItem] = Field(default_factory=list)


class NoteSheetAttendanceCompletionRequest(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    row_index: int = Field(ge=0)
    completion_date: Optional[str] = None


class NoteSheetAttendanceCompletionResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    row_index: int


class NoteSheetAttendanceReopenRequest(BaseModel):
    base_version: int = Field(ge=1)
    row_index: int = Field(ge=0)
    expected_online_sheet: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class NoteSheetAttendanceReopenResponse(NoteSheetAttendanceCompletionResponse):
    previous_completion: str


class NoteSheetAttendanceVideoRevisionCell(BaseModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)


class NoteSheetAttendanceVideoRevisionRequest(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    revision_label: str
    cells: list[NoteSheetAttendanceVideoRevisionCell] = Field(default_factory=list)


class NoteSheetAttendanceVideoRevisionResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    revision_label: str
    updated_count: int = 0
    recalculation: dict[str, Any] = Field(default_factory=dict)


class NoteSheetAttendanceCourseScriptStatusItem(BaseModel):
    row_index: int
    course_type: str = ""
    course_name: str = ""
    online_sheet: str = ""
    url: str = ""
    target_stem: str = ""
    target_filename: str = ""
    exists: bool = False
    existing_path: str = ""
    can_generate: bool = False
    reason: str = ""


class NoteSheetAttendanceCourseScriptStatusesResponse(BaseModel):
    statuses: list[NoteSheetAttendanceCourseScriptStatusItem] = Field(default_factory=list)


class NoteSheetAttendanceCourseScriptGenerationRequest(BaseModel):
    row_index: int = Field(ge=0)


class NoteSheetAttendanceCourseScriptGenerationResponse(BaseModel):
    status: NoteSheetAttendanceCourseScriptStatusItem
    source_filename: str = ""
    source_path: str = ""
    created_path: str = ""


class NoteSheetAttendanceCourseScriptOrganizeItem(BaseModel):
    row_index: int
    course_type: str = ""
    online_sheet: str = ""
    target_filename: str = ""
    completed: bool = False
    source_path: str = ""
    target_path: str = ""
    reason: str = ""


class NoteSheetAttendanceCourseScriptOrganizeResponse(BaseModel):
    moved: list[NoteSheetAttendanceCourseScriptOrganizeItem] = Field(default_factory=list)
    skipped: list[NoteSheetAttendanceCourseScriptOrganizeItem] = Field(default_factory=list)


class NoteSheetAttendanceLinkCountUpdateRequest(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    field_key: Literal["lesson_links", "clockin_links"]
    row_index: Optional[int] = Field(default=None, ge=0)


class NoteSheetAttendanceLinkCountUpdateItem(BaseModel):
    row_index: int
    course_name: str = ""
    lookup_name: str = ""
    value: str = ""
    total_count: int = 0
    linked_count: int = 0
    reason: str = ""


class NoteSheetAttendanceLinkCountUpdateResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    updated: list[NoteSheetAttendanceLinkCountUpdateItem] = Field(default_factory=list)
    skipped: list[NoteSheetAttendanceLinkCountUpdateItem] = Field(default_factory=list)


class WorkbookSummaryResponse(BaseModel):
    id: int
    title: str
    owner_user_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    updated_by_user_id: Optional[int] = None
    created_at: float
    updated_at: float
    deleted_at: Optional[float] = None
    deleted_by_user_id: Optional[int] = None
    sheet_count: int = 0
    access: Optional[NoteSheetResourceAccess] = None


class WorkbookDetailResponse(WorkbookSummaryResponse):
    sheets: list[NoteSheetSummaryResponse] = Field(default_factory=list)
    defined_names: list[NoteSheetDefinedNameItem] = Field(default_factory=list)


class NoteSheetTrashResponse(BaseModel):
    sheets: list[NoteSheetSummaryResponse] = Field(default_factory=list)
    workbooks: list[WorkbookSummaryResponse] = Field(default_factory=list)


class NoteSheetResourceAccessGrantItem(BaseModel):
    subject_type: Literal["anonymous", "user"]
    subject_key: str
    subject_user_id: Optional[int] = None
    username: str = ""
    nickname: str = ""
    role: Literal["deny", "viewer", "editor", "manager"]


class NoteSheetResourceAccessGrantUpdate(BaseModel):
    subject_type: Literal["anonymous", "user"]
    username: Optional[str] = None
    subject_user_id: Optional[int] = None
    role: Literal["none", "deny", "viewer", "editor", "manager"]


class NoteSheetResourceAccessUpdateRequest(BaseModel):
    grants: list[NoteSheetResourceAccessGrantUpdate] = Field(default_factory=list)


class NoteSheetResourceAccessResponse(BaseModel):
    resource_type: Literal["workbook", "sheet"]
    resource_id: int
    access: NoteSheetResourceAccess
    grants: list[NoteSheetResourceAccessGrantItem] = Field(default_factory=list)


class NoteSheetAccessUserOption(BaseModel):
    id: int
    username: str
    nickname: str = ""


class NoteSheetAccessUserOptionsResponse(BaseModel):
    users: list[NoteSheetAccessUserOption] = Field(default_factory=list)


class NoteSheetDefinedNameWorksheetScope(BaseModel):
    sheet_id: int
    sheet_title: str = ""
    sheet_version: int | None = None
    names: list[NoteSheetDefinedNameItem] = Field(default_factory=list)


class NoteSheetDefinedNamesUpdateRequest(BaseModel):
    base_version: int | None = Field(default=None, ge=1)
    names: list[NoteSheetDefinedNameItem] = Field(default_factory=list)
    worksheets: list[NoteSheetDefinedNameWorksheetScope] = Field(default_factory=list)


class NoteSheetDefinedNamesResponse(BaseModel):
    workbook_id: int | None = None
    sheet_id: int | None = None
    sheet_version: int | None = None
    workbook: list[NoteSheetDefinedNameItem] = Field(default_factory=list)
    worksheet: list[NoteSheetDefinedNameItem] = Field(default_factory=list)
    worksheets: list[NoteSheetDefinedNameWorksheetScope] = Field(default_factory=list)
    effective: list[NoteSheetDefinedNameItem] = Field(default_factory=list)


class WorkbookCreateRequest(BaseModel):
    title: str = ""


class WorkbookUpdateRequest(BaseModel):
    title: str = ""


class WorkbookAttachSheetRequest(BaseModel):
    sheet_id: int


class WorkbookReorderSheetsRequest(BaseModel):
    sheet_ids: list[int] = Field(default_factory=list)


class WorkbookSaveAsRequest(BaseModel):
    mode: Literal["template", "duplicate"] = "duplicate"
    title: str = ""


class AttendanceCourseWorkbookActivationResponse(BaseModel):
    created: bool = False
    ready: bool = False
    workbook_id: int
    workbook_title: str = ""
    sheet_count: int = 0
    sheet_ids: list[int] = Field(default_factory=list)
    sheet_titles: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _normalize_created_document_json(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        return _create_default_sheet_document()
    return _canonicalize_sheet_document_links(dict(value), migrate_legacy_links=True)


def _rename_registration_group_column(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if NOTE_SHEET_REGISTRATION_GROUP_COLUMN in columns or "组号" not in columns:
        return normalized, False

    group_index = columns.index("组号")
    next_columns = list(columns)
    next_columns[group_index] = NOTE_SHEET_REGISTRATION_GROUP_COLUMN
    next_document = dict(normalized)
    next_document["columns"] = next_columns

    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        next_grid_rows = [_normalize_sheet_row(row, len(columns)) for row in grid_rows]
        field_row_index = int(normalized.get("field_row_index") or 0)
        if 0 <= field_row_index < len(next_grid_rows):
            next_grid_rows[field_row_index][group_index] = NOTE_SHEET_REGISTRATION_GROUP_COLUMN
        next_document["grid_rows"] = next_grid_rows

    configs = normalized.get("column_configs")
    if isinstance(configs, dict):
        next_configs = dict(configs)
        source_config = next_configs.pop("组号", None)
        if isinstance(source_config, dict) and NOTE_SHEET_REGISTRATION_GROUP_COLUMN not in next_configs:
            next_configs[NOTE_SHEET_REGISTRATION_GROUP_COLUMN] = source_config
        next_document["column_configs"] = next_configs
    return next_document, True


def _relocate_registration_refunded_column(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if "已返款" not in columns or columns[-1] == "已返款":
        return normalized, False

    refunded_index = columns.index("已返款")
    refunded_values = [
        _normalize_sheet_row(row, len(columns))[refunded_index]
        for row in _extract_document_rows(normalized)
    ]
    refunded_config = None
    configs = normalized.get("column_configs")
    if isinstance(configs, dict) and isinstance(configs.get("已返款"), dict):
        refunded_config = dict(configs["已返款"])

    next_document = _delete_document_column(normalized, delete_index=refunded_index)
    next_document = _insert_document_column(
        next_document,
        insert_index=len(_normalize_document_columns(next_document)),
        header="已返款",
        width=88,
    )
    next_columns = _normalize_document_columns(next_document)
    next_rows = [_normalize_sheet_row(row, len(next_columns)) for row in _extract_document_rows(next_document)]
    for row, value in zip(next_rows, refunded_values):
        row[-1] = value
    next_document = _replace_document_data_rows(next_document, next_rows)
    next_configs = dict(next_document.get("column_configs")) if isinstance(next_document.get("column_configs"), dict) else {}
    next_configs["已返款"] = refunded_config or {}
    next_document["column_configs"] = next_configs
    return next_document, True


def _normalize_registration_sheet_protocol_document(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Upgrade legacy registration headers to the live CodeYun two-row protocol."""
    normalized, changed = _rename_registration_group_column(document_json)
    columns = _normalize_document_columns(normalized)
    if not _is_registration_append_sheet(columns):
        return normalized, changed

    if NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN not in columns:
        remark_index = _get_column_index(columns, "备注")
        normalized = _insert_document_column(
            normalized,
            insert_index=(remark_index + 1) if remark_index >= 0 else min(2, len(columns)),
            header=NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN,
            width=88,
        )
        changed = True
    normalized, _linked_index = _ensure_registration_linked_user_id_column(normalized)
    normalized, refunded_changed = _relocate_registration_refunded_column(normalized)
    changed = changed or refunded_changed

    columns = _normalize_document_columns(normalized)
    column_count = len(columns)
    rows = [_normalize_sheet_row(row, column_count) for row in _extract_document_rows(normalized)]
    source_grid_rows = _extract_document_grid_rows(normalized)
    source_data_start = max(int(normalized.get("data_start_row") or 1), 1)
    note_row = [""] * column_count
    if source_data_start >= 2 and len(source_grid_rows) >= 2:
        note_row = _normalize_sheet_row(source_grid_rows[1], column_count)

    note_values = {
        "备注": "导入excel",
        "微信支付订单号": "更新订单匹配",
        "已返款": NOTE_SHEET_REGISTRATION_REFUNDED_NOTE,
        "用户ID": "更新用户匹配",
        "参考信息": "其他备注",
        NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN: NOTE_SHEET_REGISTRATION_LINKED_USER_ID_NOTE,
    }
    configs = dict(normalized.get("column_configs")) if isinstance(normalized.get("column_configs"), dict) else {}
    amount_config = configs.get("订单金额")
    if isinstance(amount_config, dict) and _normalize_sheet_text(amount_config.get("note")):
        note_values["订单金额"] = _normalize_sheet_text(amount_config.get("note"))
    for header, value in note_values.items():
        if header in columns:
            note_row[columns.index(header)] = value

    next_document = dict(normalized)
    next_document["data_start_row"] = 2
    next_document["field_row_index"] = 0
    next_document["grid_rows"] = [list(columns), note_row, *rows]
    next_document["header_groups"] = []
    next_document["merged_cells"] = []

    source_meta = normalized.get("cell_meta")
    next_meta: dict[str, Any] = {}
    if isinstance(source_meta, dict):
        for key, value in source_meta.items():
            position = _parse_cell_meta_key(key)
            if position is None:
                next_meta[str(key)] = value
                continue
            row_index, column_index = position
            if row_index == 0:
                next_meta[f"0:{column_index}"] = value
            elif row_index >= source_data_start:
                next_meta[f"{row_index - source_data_start + 2}:{column_index}"] = value

    action_map = {
        "备注": (NOTE_SHEET_CELL_ACTION_EXCEL_IMPORT_RESET, "导入excel"),
        NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN: ("registration_add_student", "新增学员"),
        "微信支付订单号": (NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH, "更新订单匹配"),
        "用户ID": (NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH, "更新用户匹配"),
        "匹配得分": (NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE, "综合更新"),
    }
    for header, (action_type, label) in action_map.items():
        if header not in columns:
            continue
        key = f"1:{columns.index(header)}"
        meta = dict(next_meta.get(key)) if isinstance(next_meta.get(key), dict) else {}
        meta["action"] = {"type": action_type, "label": label}
        next_meta[key] = meta
    next_document["cell_meta"] = next_meta

    primary_red_headers = {"备注", NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN, "姓名", "微信昵称", "手机号", "错误手机号", "微信支付订单号"}
    for header in columns:
        config = dict(configs.get(header)) if isinstance(configs.get(header), dict) else {}
        if header in NOTE_SHEET_REGISTRATION_TEMPLATE_BASE_COLUMNS or header == "已返款":
            config["header_background_color"] = NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND
            if header in primary_red_headers:
                config["header_text_color"] = "#FF0000"
            else:
                config.pop("header_text_color", None)
        else:
            config.setdefault("header_background_color", NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_BACKGROUND)
            config.setdefault("header_text_color", NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_TEXT)
        configs[header] = config
    for header, note in note_values.items():
        if header in configs:
            configs[header]["note"] = note
    if "已返款" in configs:
        configs["已返款"]["hidden"] = True
        configs["已返款"]["note"] = NOTE_SHEET_REGISTRATION_REFUNDED_NOTE
    next_document["column_configs"] = configs
    next_document["column_widths"] = [
        NOTE_SHEET_REGISTRATION_BASE_COLUMN_WIDTHS.get(header, NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_WIDTH)
        for header in columns
    ]

    view_settings = dict(normalized.get("view_settings")) if isinstance(normalized.get("view_settings"), dict) else {}
    view_settings.update({
        "show_row_numbers": True,
        "row_marker_numbering": "global",
        "row_marker_origin": "sheet",
        "show_column_markers": True,
        "column_marker_style": "letters",
        "column_note_display": "row",
        "height_mode": "fill",
        "mobile_default_view": "sheet",
        "frozen_column_count": 0,
    })
    view_settings["pagination"] = {"enabled": False, "page_size": 100}
    next_document["view_settings"] = view_settings
    return next_document, changed or next_document != document_json


def _coerce_inline_cell_object(value: Any) -> dict[str, Any] | None:
    return note_sheet_inline_links.coerce_inline_cell_object(value)


def _inline_cell_link_url(value: Any) -> str:
    return note_sheet_inline_links.inline_cell_link_url(value)


def _set_workbook_defined_names(
    session: Session,
    workbook: WorkbookDocument,
    names: list[dict[str, Any]],
) -> None:
    key = _workbook_defined_names_setting_key(workbook)
    setting = session.get(AppSetting, key)
    normalized = _normalize_defined_names(names, strict=True)
    if not normalized:
        if setting is not None:
            session.delete(setting)
        return
    if setting is None:
        setting = AppSetting(key=key)
    setting.value = {"names": normalized}
    setting.updated_at = time.time()
    session.add(setting)


def _adapt_course_template_workbook_defined_names(
    names: list[dict[str, Any]],
    *,
    target_title: str,
    target_owner_key: str,
) -> list[dict[str, Any]]:
    """Rebind cloned attendance names to the target course instead of its template."""
    is_zen_stage = _is_attendance_zen_stage_context(target_title)
    result: list[dict[str, Any]] = []
    for source in names:
        item = dict(source)
        name = _normalize_sheet_text(item.get("name"))
        if name == "开始日期":
            item["formula"] = "=课程开始日期"
        elif name == "返款说明" and is_zen_stage:
            item["formula"] = '=课程标题&"第"&返款周期&"周返款"'
        result.append(item)
    return _normalize_attendance_refund_defined_names_for_context(result, context_text=target_title)


def _list_workbook_defined_name_worksheets(
    session: Session,
    workbook: WorkbookDocument,
    current_user: User | None = None,
) -> list[dict[str, Any]]:
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    sheet_ids = [link.sheet_id for link in links]
    sheet_map = load_sheets_by_refs(session, sheet_ids)
    result: list[dict[str, Any]] = []
    seen_sheet_ids: set[str] = set()
    for link in links:
        document = sheet_map.get(str(link.sheet_id))
        if document is None:
            continue
        document_key = str(document.id)
        if document_key in seen_sheet_ids:
            continue
        seen_sheet_ids.add(document_key)
        access = _resolve_sheet_resource_access(session, document, current_user, workbook=workbook)
        if not access.capabilities.can_read:
            continue
        result.append({
            "sheet_id": _require_sheet_numeric_id(document),
            "sheet_title": document.title or "未命名工作表",
            "sheet_version": int(document.version or 1),
            "names": _get_sheet_defined_names(dict(document.document_json or {})),
        })
    return result


def _replace_sheet_defined_names(document_json: dict[str, Any], names: list[dict[str, Any]]) -> dict[str, Any]:
    next_document = dict(document_json)
    normalized = _normalize_defined_names(names, strict=True)
    if normalized:
        next_document[NOTE_SHEET_DEFINED_NAMES_KEY] = normalized
    else:
        next_document.pop(NOTE_SHEET_DEFINED_NAMES_KEY, None)
    return next_document


def _defined_names_for_formula(
    session: Session,
    document: SheetDocument,
    workbook: WorkbookDocument | None,
) -> dict[str, str]:
    names: dict[str, str] = {}
    workbook_title = _normalize_sheet_text(workbook.title if workbook is not None else "")
    course_start = _parse_attendance_course_owner_key_date(document.owner_key)
    if workbook_title:
        names["课程标题"] = f'="{workbook_title.replace(chr(34), chr(34) * 2)}"'
    if course_start is not None:
        names["课程开始日期"] = f'="{course_start.isoformat()}"'
    context_text = " ".join(
        item
        for item in [
            _normalize_sheet_text(workbook.title if workbook is not None else ""),
            _normalize_sheet_text(document.title),
        ]
        if item
    )
    effective_names = _merge_effective_defined_names(
        _get_workbook_defined_names(session, workbook),
        _get_sheet_defined_names(dict(document.document_json or {})),
    )
    for item in _normalize_attendance_refund_defined_names_for_context(
        effective_names,
        context_text=context_text,
    ):
        name = str(item.get("name") or "").strip()
        formula = _normalize_defined_name_formula(item.get("formula"))
        if name and formula:
            names[name.lower()] = formula
    return names


def _get_note_sheet_perf_log_path() -> Path:
    return get_settings().data_dir / NOTE_SHEET_PERF_LOG_DIRNAME / NOTE_SHEET_PERF_LOG_FILENAME


def _write_note_sheet_perf_log_batch(
    payload: NoteSheetPerfLogRequest,
    current_user: User | None,
) -> NoteSheetPerfLogResponse:
    entries = payload.entries[:NOTE_SHEET_PERF_LOG_MAX_ENTRIES_PER_BATCH]
    log_path = _get_note_sheet_perf_log_path()
    if not entries:
        return NoteSheetPerfLogResponse(stored_count=0, path=os.fspath(log_path))

    record = {
        "received_at": time.time(),
        "session_id": payload.session_id,
        "url": payload.url,
        "user_agent": payload.user_agent,
        "workbook_id": payload.workbook_id,
        "sheet_id": payload.sheet_id,
        "user_id": current_user.id if current_user else None,
        "entries": entries,
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _note_sheet_perf_log_lock:
        with log_path.open("a", encoding="utf-8") as file:
            file.write(line)
            file.write("\n")
    return NoteSheetPerfLogResponse(stored_count=len(entries), path=os.fspath(log_path))


def _row_has_meaningful_cell(row: Any) -> bool:
    if isinstance(row, list):
        return any(str(cell or "").strip() for cell in row)
    if isinstance(row, dict):
        return any(str(cell or "").strip() for cell in row.values())
    return bool(str(row or "").strip())


def _document_has_structural_customization(document_json: dict[str, Any]) -> bool:
    for key in (
        "header_groups",
        "cell_meta",
        "entity_columns",
        "entity_rows",
        "entity_cells",
        "column_configs",
        "grid_rows",
        "merged_cells",
        "data_start_row",
        "field_row_index",
    ):
        value = document_json.get(key)
        if key == "grid_rows":
            columns = _normalize_document_columns(document_json)
            if isinstance(value, list) and value and value != [columns]:
                return True
            continue
        if key == "data_start_row":
            if value not in (None, 1):
                return True
            continue
        if key == "field_row_index":
            if value not in (None, 0):
                return True
            continue
        if isinstance(value, dict) and value:
            return True
        if isinstance(value, list) and value:
            return True
    return False


def _document_has_meaningful_content(document_json: dict[str, Any]) -> bool:
    normalized = _normalize_document_json(document_json)
    if _normalize_document_columns(normalized) != DEFAULT_NOTE_SHEET_COLUMNS:
        return True
    if any(_row_has_meaningful_cell(row) for row in _extract_document_rows(normalized)):
        return True
    return _document_has_structural_customization(normalized)


def _is_default_blank_document(document_json: dict[str, Any]) -> bool:
    normalized = _normalize_document_json(document_json)
    return (
        _normalize_document_columns(normalized) == DEFAULT_NOTE_SHEET_COLUMNS
        and not any(_row_has_meaningful_cell(row) for row in _extract_document_rows(normalized))
        and not _document_has_structural_customization(normalized)
    )


def _reject_default_blank_overwrite(current_document: dict[str, Any], incoming_document: dict[str, Any]) -> None:
    if _document_has_meaningful_content(current_document) and _is_default_blank_document(incoming_document):
        raise HTTPException(status_code=409, detail="拒绝使用默认空表覆盖已有表格数据")


def _find_sheet_identity_index(ids: list[str], value: str | None, *, detail: str) -> int:
    needle = str(value or "").strip()
    if not needle:
        raise HTTPException(status_code=400, detail=detail)
    try:
        return ids.index(needle)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{detail}不存在") from None


def _find_sheet_identity_insert_index(ids: list[str], after_id: str | None) -> int:
    if after_id is None or str(after_id).strip() == "":
        return 0
    return _find_sheet_identity_index(ids, after_id, detail="目标位置") + 1


def _coerce_sheet_row_payload(row: Any, *, column_count: int) -> Any:
    if isinstance(row, dict):
        return dict(row)
    if isinstance(row, list):
        return _normalize_sheet_row(row, column_count)
    return [""] * column_count


def _coerce_sheet_column_header(column: Any, *, existing_columns: list[str]) -> str:
    if isinstance(column, dict):
        raw_header = column.get("header") or column.get("name") or column.get("title") or column.get("key")
    else:
        raw_header = column
    base = str(raw_header or "新列").strip() or "新列"
    if base not in existing_columns:
        return base
    suffix = 2
    while f"{base}{suffix}" in existing_columns:
        suffix += 1
    return f"{base}{suffix}"


def _extract_sheet_column_width(column: Any) -> int:
    if isinstance(column, dict):
        try:
            width = float(column.get("width"))
        except (TypeError, ValueError):
            width = 96
        if isfinite(width) and width > 0:
            return int(round(width))
    return 96


def _extract_sheet_column_config(column: Any) -> dict[str, Any]:
    if not isinstance(column, dict):
        return {}
    config = column.get("config")
    return dict(config) if isinstance(config, dict) else {}


def _shift_merged_cell_rows_for_insert(merged_cells: Any, insert_index: int, amount: int, *, row_offset: int = 0) -> list[Any]:
    if not isinstance(merged_cells, list) or amount <= 0:
        return list(merged_cells) if isinstance(merged_cells, list) else []
    effective_insert_index = insert_index + row_offset
    shifted: list[Any] = []
    for cell in merged_cells:
        normalized = dict(cell) if isinstance(cell, dict) else None
        if normalized is None:
            continue
        row = int(normalized.get("row") or 0)
        col = int(normalized.get("col") or 0)
        rowspan = max(int(normalized.get("rowspan") or 1), 1)
        colspan = max(int(normalized.get("colspan") or 1), 1)
        if row < effective_insert_index < row + rowspan:
            rowspan += amount
        elif row >= effective_insert_index:
            row += amount
        if rowspan > 1 or colspan > 1:
            shifted.append({"row": row, "col": col, "rowspan": rowspan, "colspan": colspan})
    return shifted


def _remap_cell_meta_columns(cell_meta: Any, column_index_map: dict[int, int | None]) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}
    remapped: dict[str, Any] = {}
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            remapped[str(key)] = meta
            continue
        row_index, column_index = parsed
        next_column_index = column_index_map.get(column_index)
        if next_column_index is None:
            continue
        remapped[f"{row_index}:{next_column_index}"] = meta
    return remapped


def _move_list_item(values: list[Any], source_index: int, insert_index: int) -> list[Any]:
    next_values = list(values)
    item = next_values.pop(source_index)
    adjusted_insert_index = insert_index - 1 if source_index < insert_index else insert_index
    next_values.insert(min(max(adjusted_insert_index, 0), len(next_values)), item)
    return next_values


def _sheet_patch_data_row_meta_key(document_json: dict[str, Any], row_index: int, column_index: int) -> str:
    return f"{_normalize_document_data_start_row(document_json) + row_index}:{column_index}"


def _sheet_patch_require_int(value: Any, detail: str) -> int:
    if value is None:
        raise HTTPException(status_code=400, detail=detail)
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=detail) from None


def _sheet_patch_validate_data_cell(
    *,
    row_index: int,
    column_index: int,
    rows: list[Any],
    columns: list[str],
    allow_trailing_row: bool = False,
) -> None:
    if column_index < 0 or column_index >= len(columns):
        raise HTTPException(status_code=400, detail="列号超出表格范围")
    if row_index < 0 or row_index > len(rows) or (row_index == len(rows) and not allow_trailing_row):
        raise HTTPException(status_code=400, detail="行号超出表格范围")


def _sheet_patch_validate_grid_range(
    *,
    row: int,
    col: int,
    rowspan: int,
    colspan: int,
    row_count: int,
    column_count: int,
) -> None:
    if row < 0 or col < 0 or row >= row_count or col >= column_count:
        raise HTTPException(status_code=400, detail="合并范围超出表格范围")
    if rowspan <= 1 and colspan <= 1:
        raise HTTPException(status_code=400, detail="合并范围至少需要跨两格")
    if row + rowspan > row_count or col + colspan > column_count:
        raise HTTPException(status_code=400, detail="合并范围超出表格范围")


def _sheet_ranges_overlap(left: dict[str, int], right: dict[str, int]) -> bool:
    left_row_end = int(left["row"]) + int(left["rowspan"])
    left_col_end = int(left["col"]) + int(left["colspan"])
    right_row_end = int(right["row"]) + int(right["rowspan"])
    right_col_end = int(right["col"]) + int(right["colspan"])
    return (
        int(left["row"]) < right_row_end
        and int(right["row"]) < left_row_end
        and int(left["col"]) < right_col_end
        and int(right["col"]) < left_col_end
    )


def _normalize_sheet_merged_cell(item: Any, *, row_count: int, column_count: int) -> dict[str, int] | None:
    if not isinstance(item, dict):
        return None
    try:
        row = int(item.get("row"))
        col = int(item.get("col"))
        rowspan = int(item.get("rowspan") or 1)
        colspan = int(item.get("colspan") or 1)
    except (TypeError, ValueError):
        return None
    if row < 0 or col < 0 or row >= row_count or col >= column_count or (rowspan <= 1 and colspan <= 1):
        return None
    if row + rowspan > row_count or col + colspan > column_count:
        return None
    return {"row": row, "col": col, "rowspan": rowspan, "colspan": colspan}


def _normalize_sheet_merged_cells(source: Any, *, row_count: int, column_count: int) -> list[dict[str, int]]:
    if not isinstance(source, list):
        return []
    cells: list[dict[str, int]] = []
    for item in source:
        cell = _normalize_sheet_merged_cell(item, row_count=row_count, column_count=column_count)
        if cell is None:
            continue
        if any(_sheet_ranges_overlap(cell, existing) for existing in cells):
            continue
        cells.append(cell)
    return cells


def _rebase_stale_cell_patch_ops(
    document_json: dict[str, Any],
    ops: list[NoteSheetPatchOperation],
) -> list[NoteSheetPatchOperation]:
    """Rebase identified edits only when the properties being changed are unchanged."""

    normalized, _identity_changed = _ensure_sheet_document_identity(
        deepcopy(_normalize_document_json(document_json))
    )
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    row_ids = list(normalized.get("row_ids")) if isinstance(normalized.get("row_ids"), list) else []
    column_ids = list(normalized.get("column_ids")) if isinstance(normalized.get("column_ids"), list) else []
    cell_meta = _extract_document_cell_meta(normalized)
    rebased: list[NoteSheetPatchOperation] = []

    for operation in ops:
        if operation.op in {"set-column-width", "set-column-config"}:
            if not operation.column_id or operation.column_id not in column_ids:
                raise HTTPException(status_code=409, detail="当前修改列已变化，请刷新后合并")
            column_index = column_ids.index(operation.column_id)
            updates = {"column_index": column_index}
            if operation.op == "set-column-width":
                widths = normalized.get("column_widths") or []
                current = widths[column_index] if column_index < len(widths) else None
                if current != operation.width and (
                    "expected_width" not in operation.model_fields_set
                    or current != operation.expected_width
                ):
                    raise HTTPException(status_code=409, detail="当前列宽已更新，请刷新后合并")
            else:
                current = dict((normalized.get("column_configs") or {}).get(columns[column_index]) or {})
                desired = dict(operation.config or {})
                if "expected_config" not in operation.model_fields_set:
                    if current != desired:
                        raise HTTPException(status_code=409, detail="当前列设置已更新，请刷新后合并")
                else:
                    expected = dict(operation.expected_config or {})
                    # Merge only changed properties: a wrap edit must preserve a
                    # concurrent filter/color edit on the same column.
                    missing = object()
                    merged = dict(current)
                    for key in expected.keys() | desired.keys():
                        before, after = expected.get(key, missing), desired.get(key, missing)
                        if before == after:
                            continue
                        actual = current.get(key, missing)
                        if actual != before and actual != after:
                            raise HTTPException(status_code=409, detail="当前列设置已更新，请刷新后合并")
                        if after is missing:
                            merged.pop(key, None)
                        else:
                            merged[key] = after
                    updates["config"] = merged
            rebased.append(operation.model_copy(update=updates))
            continue
        if operation.op not in {"set-cell-value", "set-cell-meta"}:
            raise HTTPException(status_code=409, detail="工作表结构或设置已变化，请重新读取后再写入")
        if not operation.row_id or not operation.column_id:
            raise HTTPException(status_code=409, detail="工作表行列身份已变化，请重新读取后再写入")
        try:
            row_index = row_ids.index(operation.row_id)
            column_index = column_ids.index(operation.column_id)
        except ValueError:
            raise HTTPException(status_code=409, detail="当前修改位置已被删除或移动，请刷新后重试") from None

        _sheet_patch_validate_data_cell(
            row_index=row_index,
            column_index=column_index,
            rows=rows,
            columns=columns,
        )
        if operation.op == "set-cell-value":
            current_cells = _normalize_sheet_row(rows[row_index], len(columns))
            current_value = _normalize_restricted_cell_value(current_cells[column_index])
            expected_value = _normalize_restricted_cell_value(operation.expected_value)
            desired_value = _normalize_restricted_cell_value(operation.value)
            # A request may be delivered again after its first response was lost, or
            # the grid may emit the same effective edit through two UI paths.  Once
            # the target already has the requested value this mutation is complete,
            # not a conflict, even when its base version is stale.
            if current_value == desired_value:
                rebased.append(operation.model_copy(update={
                    "row_index": row_index,
                    "column_index": column_index,
                }))
                continue
            if "expected_value" not in operation.model_fields_set:
                raise HTTPException(status_code=409, detail="工作表版本已变化，请重新读取后再写入")
            if current_value != expected_value:
                raise HTTPException(status_code=409, detail="当前单元格已被系统任务或其他页面更新，请刷新后合并")
        else:
            meta_key = _sheet_patch_data_row_meta_key(normalized, row_index, column_index)
            current_meta = cell_meta.get(meta_key) if isinstance(cell_meta.get(meta_key), dict) else {}
            desired_meta = dict(operation.meta or {})
            if current_meta == desired_meta:
                rebased.append(operation.model_copy(update={
                    "row_index": row_index,
                    "column_index": column_index,
                }))
                continue
            if "expected_meta" not in operation.model_fields_set:
                raise HTTPException(status_code=409, detail="工作表版本已变化，请重新读取后再写入")
            if current_meta != dict(operation.expected_meta or {}):
                raise HTTPException(status_code=409, detail="当前单元格格式已被系统任务或其他页面更新，请刷新后合并")

        rebased.append(operation.model_copy(update={
            "row_index": row_index,
            "column_index": column_index,
        }))

    return rebased


def _can_apply_note_sheet_cell_patch_fast(
    document: SheetDocument,
    document_json: dict[str, Any],
    ops: list[NoteSheetPatchOperation],
) -> bool:
    """Use copy-on-write for ordinary cells in an already identified document."""

    if (
        not ops
        or bool(document_json.get("entity_cells"))
        or _is_registration_sheet(document)
        or _is_attendance_questionnaire_data_sheet(document)
        or _normalize_sheet_text(document.sheet_key) == "attendance"
        or _normalize_sheet_text(document.owner_type) == "course_workbook"
        or any(operation.op not in {"set-cell-value", "set-cell-meta"} for operation in ops)
    ):
        return False

    columns = document_json.get("columns")
    rows = document_json.get("rows")
    row_ids = document_json.get("row_ids")
    column_ids = document_json.get("column_ids")
    if not all(isinstance(value, list) for value in (columns, rows, row_ids, column_ids)):
        return False
    if len(row_ids) != len(rows) or len(column_ids) != len(columns):
        return False
    return all(
        operation.row_index is not None
        and operation.column_index is not None
        and 0 <= int(operation.row_index) < len(rows)
        and 0 <= int(operation.column_index) < len(columns)
        for operation in ops
    )


def _apply_note_sheet_cell_patch_ops_fast(
    document_json: dict[str, Any],
    ops: list[NoteSheetPatchOperation],
) -> tuple[dict[str, Any], int]:
    """Apply an identified cell batch without normalizing and copying every cell."""

    columns = _normalize_document_columns(document_json)
    source_rows = _extract_document_rows(document_json)
    row_ids = list(document_json.get("row_ids") or [])
    column_ids = list(document_json.get("column_ids") or [])
    next_document = dict(document_json)
    next_rows = list(source_rows)
    source_grid_rows = document_json.get("grid_rows")
    next_grid_rows = list(source_grid_rows) if isinstance(source_grid_rows, list) else None
    cell_meta = _extract_document_cell_meta(document_json)
    cell_meta_changed = False
    changed_row_indexes: set[int] = set()
    updated_cell_count = 0

    for operation in ops:
        row_index = _sheet_patch_require_int(operation.row_index, "缺少行号")
        column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
        _sheet_patch_validate_data_cell(
            row_index=row_index,
            column_index=column_index,
            rows=source_rows,
            columns=columns,
        )
        if operation.row_id and str(operation.row_id) != str(row_ids[row_index]):
            raise HTTPException(status_code=409, detail="工作表行身份已变化，请重新读取后再写入")
        if operation.column_id and str(operation.column_id) != str(column_ids[column_index]):
            raise HTTPException(status_code=409, detail="工作表列身份已变化，请重新读取后再写入")

        if operation.op == "set-cell-value":
            current_row = next_rows[row_index]
            current_cells = _normalize_sheet_row(current_row, len(columns))
            if _normalize_restricted_cell_value(current_cells[column_index]) == _normalize_restricted_cell_value(operation.value):
                continue
            next_rows[row_index] = _set_row_cell_value(current_row, columns, column_index, operation.value)
            changed_row_indexes.add(row_index)
            updated_cell_count += 1
            continue

        key = _sheet_patch_data_row_meta_key(document_json, row_index, column_index)
        meta = dict(operation.meta or {})
        current_meta = cell_meta.get(key) if isinstance(cell_meta.get(key), dict) else {}
        if current_meta == meta:
            continue
        if meta:
            cell_meta[key] = meta
        else:
            cell_meta.pop(key, None)
        cell_meta_changed = True

    if changed_row_indexes:
        next_document["rows"] = next_rows
        if next_grid_rows is not None:
            data_start_row = _normalize_document_data_start_row(document_json)
            for row_index in changed_row_indexes:
                grid_index = data_start_row + row_index
                if grid_index < len(next_grid_rows):
                    next_grid_rows[grid_index] = next_rows[row_index]
            next_document["grid_rows"] = next_grid_rows

    if cell_meta_changed:
        if cell_meta:
            next_document["cell_meta"] = cell_meta
        else:
            next_document.pop("cell_meta", None)

    # Formula cells cannot retain rich-text formatting. Limit the cleanup to
    # touched targets instead of scanning every cell in a large document.
    if changed_row_indexes or cell_meta_changed:
        next_cell_meta = _extract_document_cell_meta(next_document)
        rich_text_changed = False
        for operation in ops:
            row_index = int(operation.row_index or 0)
            column_index = int(operation.column_index or 0)
            current_row = next_rows[row_index]
            current_cells = _normalize_sheet_row(current_row, len(columns))
            if not _is_formula_expression(current_cells[column_index]):
                continue
            key = _sheet_patch_data_row_meta_key(document_json, row_index, column_index)
            entry = next_cell_meta.get(key)
            next_entry = _remove_rich_text_from_meta_entry(entry)
            if next_entry is entry:
                continue
            if next_entry is None:
                next_cell_meta.pop(key, None)
            else:
                next_cell_meta[key] = next_entry
            rich_text_changed = True
        if rich_text_changed:
            if next_cell_meta:
                next_document["cell_meta"] = next_cell_meta
            else:
                next_document.pop("cell_meta", None)

    return next_document, updated_cell_count


def _apply_note_sheet_patch_ops(document_json: dict[str, Any], ops: list[NoteSheetPatchOperation]) -> tuple[dict[str, Any], int]:
    next_document, _identity_changed = _ensure_sheet_document_identity(deepcopy(_normalize_document_json(document_json)))
    columns = _normalize_document_columns(next_document)
    rows = _extract_document_rows(next_document)
    row_ids = list(next_document.get("row_ids")) if isinstance(next_document.get("row_ids"), list) else []
    column_ids = list(next_document.get("column_ids")) if isinstance(next_document.get("column_ids"), list) else []
    grid_rows = _extract_document_grid_rows(next_document)
    row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
    column_count = len(columns)
    updated_cell_count = 0

    for operation in ops:
        if operation.op == "set-cell-value":
            row_index = _sheet_patch_require_int(operation.row_index, "缺少行号")
            column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
            if row_index == len(rows) and operation.row_id:
                new_row_id = str(operation.row_id).strip()
                if new_row_id and new_row_id not in row_ids:
                    rows.append([""] * len(columns))
                    row_ids.append(new_row_id)
                    next_document["row_ids"] = row_ids
                    next_document = _replace_document_data_rows(next_document, rows)
            _sheet_patch_validate_data_cell(row_index=row_index, column_index=column_index, rows=rows, columns=columns)
            current_row = rows[row_index]
            current_cells = _normalize_sheet_row(current_row, len(columns))
            if _normalize_restricted_cell_value(current_cells[column_index]) == _normalize_restricted_cell_value(operation.value):
                continue
            rows[row_index] = _set_row_cell_value(current_row, columns, column_index, operation.value)
            next_document = _replace_document_data_rows(next_document, rows)
            grid_rows = _extract_document_grid_rows(next_document)
            row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
            updated_cell_count += 1
            continue

        if operation.op == "set-cell-meta":
            row_index = _sheet_patch_require_int(operation.row_index, "缺少行号")
            column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
            if row_index == len(rows) and operation.row_id:
                new_row_id = str(operation.row_id).strip()
                if new_row_id and new_row_id not in row_ids:
                    rows.append([""] * len(columns))
                    row_ids.append(new_row_id)
                    next_document["row_ids"] = row_ids
                    next_document = _replace_document_data_rows(next_document, rows)
            _sheet_patch_validate_data_cell(row_index=row_index, column_index=column_index, rows=rows, columns=columns)
            cell_meta = _extract_document_cell_meta(next_document)
            key = _sheet_patch_data_row_meta_key(next_document, row_index, column_index)
            meta = dict(operation.meta or {})
            if meta:
                cell_meta[key] = meta
            else:
                cell_meta.pop(key, None)
            if cell_meta:
                next_document["cell_meta"] = cell_meta
            else:
                next_document.pop("cell_meta", None)
            continue

        if operation.op == "set-column-width":
            column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
            if column_index < 0 or column_index >= column_count:
                raise HTTPException(status_code=400, detail="列号超出表格范围")
            try:
                width = float(operation.width)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="列宽无效") from None
            if not isfinite(width) or width <= 0:
                raise HTTPException(status_code=400, detail="列宽无效")
            widths = list(next_document.get("column_widths")) if isinstance(next_document.get("column_widths"), list) else []
            if len(widths) < column_count:
                widths.extend([None] * (column_count - len(widths)))
            widths[column_index] = int(round(width))
            next_document["column_widths"] = widths[:column_count]
            continue

        if operation.op in {"set-column-hidden", "set-column-config"}:
            column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
            if column_index < 0 or column_index >= column_count:
                raise HTTPException(status_code=400, detail="列号超出表格范围")
            header = columns[column_index]
            column_configs = dict(next_document.get("column_configs")) if isinstance(next_document.get("column_configs"), dict) else {}
            current_config = dict(column_configs.get(header)) if isinstance(column_configs.get(header), dict) else {}
            if operation.op == "set-column-hidden":
                if operation.hidden is None:
                    raise HTTPException(status_code=400, detail="缺少隐藏状态")
                if operation.hidden:
                    current_config["hidden"] = True
                else:
                    current_config.pop("hidden", None)
                    current_config.pop("restore_index", None)
            else:
                current_config = dict(operation.config or {})
            if current_config:
                column_configs[header] = current_config
            else:
                column_configs.pop(header, None)
            if column_configs:
                next_document["column_configs"] = column_configs
            else:
                next_document.pop("column_configs", None)
            continue

        if operation.op == "merge-cells":
            row = _sheet_patch_require_int(operation.row, "缺少合并起始行")
            col = _sheet_patch_require_int(operation.col, "缺少合并起始列")
            rowspan = _sheet_patch_require_int(operation.rowspan, "缺少合并行数")
            colspan = _sheet_patch_require_int(operation.colspan, "缺少合并列数")
            _sheet_patch_validate_grid_range(row=row, col=col, rowspan=rowspan, colspan=colspan, row_count=row_count, column_count=column_count)
            next_cell = {"row": row, "col": col, "rowspan": rowspan, "colspan": colspan}
            merged_cells = _normalize_sheet_merged_cells(next_document.get("merged_cells"), row_count=row_count, column_count=column_count)
            if any(_sheet_ranges_overlap(next_cell, existing) for existing in merged_cells):
                raise HTTPException(status_code=400, detail="合并范围与已有合并单元格重叠")
            next_document["merged_cells"] = [*merged_cells, next_cell]
            continue

        if operation.op == "unmerge-cells":
            row = _sheet_patch_require_int(operation.row, "缺少取消合并行")
            col = _sheet_patch_require_int(operation.col, "缺少取消合并列")
            merged_cells = _normalize_sheet_merged_cells(next_document.get("merged_cells"), row_count=row_count, column_count=column_count)
            next_document["merged_cells"] = [
                cell
                for cell in merged_cells
                if not (
                    int(cell["row"]) <= row < int(cell["row"]) + int(cell["rowspan"])
                    and int(cell["col"]) <= col < int(cell["col"]) + int(cell["colspan"])
                )
            ]
            continue

        if operation.op == "insert-row":
            insert_index = _find_sheet_identity_insert_index(row_ids, operation.after_row_id)
            next_row = _coerce_sheet_row_payload(operation.row, column_count=column_count)
            next_row_id = str(operation.row_id or "").strip() or _new_sheet_row_id()
            if next_row_id in row_ids:
                raise HTTPException(status_code=400, detail="row_id 已存在")
            rows = _remap_patch_rows_formula_references(
                next_document, rows, columns,
                {index: index + 1 if index >= insert_index else index for index in range(len(rows))},
            )
            rows = [*rows[:insert_index], next_row, *rows[insert_index:]]
            row_ids = [*row_ids[:insert_index], next_row_id, *row_ids[insert_index:]]
            next_document = _replace_document_data_rows(next_document, rows)
            next_document["row_ids"] = row_ids
            data_start_row = _normalize_document_data_start_row(next_document)
            if "cell_meta" in next_document:
                next_document["cell_meta"] = _shift_cell_meta_rows_for_insert(
                    next_document.get("cell_meta"),
                    insert_index,
                    1,
                    row_offset=data_start_row,
                )
            if "merged_cells" in next_document:
                next_document["merged_cells"] = _shift_merged_cell_rows_for_insert(
                    next_document.get("merged_cells"),
                    insert_index,
                    1,
                    row_offset=data_start_row,
                )
            grid_rows = _extract_document_grid_rows(next_document)
            row_count = max(len(grid_rows), data_start_row + len(rows))
            continue

        if operation.op == "delete-row":
            delete_index = _find_sheet_identity_index(row_ids, operation.row_id, detail="行 ID")
            rows = _remap_patch_rows_formula_references(
                next_document, rows, columns,
                {
                    index: None if index == delete_index else index - 1 if index > delete_index else index
                    for index in range(len(rows))
                },
            )
            rows = [*rows[:delete_index], *rows[delete_index + 1:]]
            row_ids = [*row_ids[:delete_index], *row_ids[delete_index + 1:]]
            next_document = _replace_document_data_rows(next_document, rows)
            next_document["row_ids"] = row_ids
            data_start_row = _normalize_document_data_start_row(next_document)
            if "cell_meta" in next_document:
                next_document["cell_meta"] = _shift_cell_meta_rows_for_delete(
                    next_document.get("cell_meta"),
                    delete_index,
                    row_offset=data_start_row,
                )
            if "merged_cells" in next_document:
                next_document["merged_cells"] = _shift_merged_cell_rows_for_delete(
                    next_document.get("merged_cells"),
                    delete_index,
                    row_offset=data_start_row,
                )
            grid_rows = _extract_document_grid_rows(next_document)
            row_count = max(len(grid_rows), data_start_row + len(rows))
            continue

        if operation.op == "move-row":
            if _normalize_sheet_merged_cells(next_document.get("merged_cells"), row_count=row_count, column_count=column_count):
                raise HTTPException(status_code=400, detail="存在合并单元格时暂不支持移动行")
            source_index = _find_sheet_identity_index(row_ids, operation.row_id, detail="行 ID")
            insert_index = _find_sheet_identity_insert_index(row_ids, operation.after_row_id)
            if insert_index == source_index or insert_index == source_index + 1:
                continue
            order = _move_list_item(list(range(len(rows))), source_index, insert_index)
            row_index_map = {old_index: new_index for new_index, old_index in enumerate(order)}
            rows = _remap_patch_rows_formula_references(next_document, rows, columns, row_index_map)
            rows = [rows[old_index] for old_index in order]
            row_ids = [row_ids[old_index] for old_index in order]
            next_document = _replace_document_data_rows(next_document, rows)
            next_document["row_ids"] = row_ids
            if "cell_meta" in next_document:
                next_document["cell_meta"] = _remap_cell_meta_rows(
                    next_document.get("cell_meta"),
                    row_index_map,
                    row_offset=_normalize_document_data_start_row(next_document),
                )
            grid_rows = _extract_document_grid_rows(next_document)
            row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
            continue

        if operation.op == "insert-column":
            insert_index = _find_sheet_identity_insert_index(column_ids, operation.after_column_id)
            header = _coerce_sheet_column_header(operation.column, existing_columns=columns)
            next_column_id = str(operation.column_id or "").strip() or _new_sheet_column_id()
            if next_column_id in column_ids:
                raise HTTPException(status_code=400, detail="column_id 已存在")
            next_document = _insert_document_column(
                next_document,
                insert_index=insert_index,
                header=header,
                width=_extract_sheet_column_width(operation.column),
            )
            column_ids = [*column_ids[:insert_index], next_column_id, *column_ids[insert_index:]]
            next_document["column_ids"] = column_ids
            config = _extract_sheet_column_config(operation.column)
            if config:
                column_configs = dict(next_document.get("column_configs")) if isinstance(next_document.get("column_configs"), dict) else {}
                column_configs[header] = config
                next_document["column_configs"] = column_configs
            columns = _normalize_document_columns(next_document)
            rows = _extract_document_rows(next_document)
            grid_rows = _extract_document_grid_rows(next_document)
            column_count = len(columns)
            row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
            continue

        if operation.op == "delete-column":
            delete_index = _find_sheet_identity_index(column_ids, operation.column_id, detail="列 ID")
            if len(columns) <= 1:
                raise HTTPException(status_code=400, detail="至少保留一列")
            next_document = _delete_document_column(next_document, delete_index=delete_index)
            column_ids = [*column_ids[:delete_index], *column_ids[delete_index + 1:]]
            next_document["column_ids"] = column_ids
            columns = _normalize_document_columns(next_document)
            rows = _extract_document_rows(next_document)
            grid_rows = _extract_document_grid_rows(next_document)
            column_count = len(columns)
            row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
            continue

        if operation.op == "move-column":
            if _normalize_sheet_merged_cells(next_document.get("merged_cells"), row_count=row_count, column_count=column_count):
                raise HTTPException(status_code=400, detail="存在合并单元格时暂不支持移动列")
            source_index = _find_sheet_identity_index(column_ids, operation.column_id, detail="列 ID")
            insert_index = _find_sheet_identity_insert_index(column_ids, operation.after_column_id)
            if insert_index == source_index or insert_index == source_index + 1:
                continue
            order = _move_list_item(list(range(column_count)), source_index, insert_index)
            column_index_map = {old_index: new_index for new_index, old_index in enumerate(order)}
            next_columns = [columns[old_index] for old_index in order]
            original_grid_rows = _extract_document_grid_rows(next_document)
            next_rows: list[Any] = []
            for row in rows:
                remapped_row = _remap_row_formula_cell_references(row, columns=columns, column_index_map=column_index_map)
                normalized_row = _normalize_sheet_row(remapped_row, column_count)
                next_rows.append([normalized_row[old_index] for old_index in order])
            next_document = {
                **next_document,
                "columns": next_columns,
            }
            next_document = _replace_document_data_rows(next_document, next_rows)
            next_document["column_ids"] = [column_ids[old_index] for old_index in order]
            source_widths = next_document.get("column_widths")
            if isinstance(source_widths, list):
                widths = [*source_widths, *([None] * max(column_count - len(source_widths), 0))]
                next_document["column_widths"] = [widths[old_index] for old_index in order]
            if original_grid_rows:
                next_document["grid_rows"] = [
                    [_normalize_sheet_row(_remap_row_formula_cell_references(row, columns=columns, column_index_map=column_index_map), column_count)[old_index] for old_index in order]
                    for row in original_grid_rows
                ]
            if "cell_meta" in next_document:
                next_document["cell_meta"] = _remap_cell_meta_columns(next_document.get("cell_meta"), column_index_map)
            columns = _normalize_document_columns(next_document)
            rows = _extract_document_rows(next_document)
            column_ids = list(next_document.get("column_ids")) if isinstance(next_document.get("column_ids"), list) else []
            grid_rows = _extract_document_grid_rows(next_document)
            column_count = len(columns)
            row_count = max(len(grid_rows), _normalize_document_data_start_row(next_document) + len(rows))
            continue

    return next_document, updated_cell_count


def _validate_note_sheet_patch_access(
    *,
    access: NoteSheetResourceAccess,
    current_user: User | None,
    operations: list[NoteSheetPatchOperation],
    columns: list[str],
    rows: list[Any],
) -> None:
    editable_columns = {
        int(index)
        for index in access.capabilities.editable_data_columns
        if 0 <= int(index) < len(columns)
    }
    can_edit_all_data = bool(access.capabilities.can_edit_data)
    if not can_edit_all_data and not editable_columns:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if can_edit_all_data and current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")

    for operation in operations:
        if operation.op == "set-cell-value":
            row_index = _sheet_patch_require_int(operation.row_index, "缺少行号")
            column_index = _sheet_patch_require_int(operation.column_index, "缺少列号")
            _sheet_patch_validate_data_cell(
                row_index=row_index,
                column_index=column_index,
                rows=rows,
                columns=columns,
                allow_trailing_row=bool(operation.row_id),
            )
            if not can_edit_all_data and column_index not in editable_columns:
                raise HTTPException(status_code=403, detail="游客只能编辑开放列")
            continue

        if not can_edit_all_data:
            raise HTTPException(status_code=403, detail="没有该资源权限")


def _reject_paginated_document_truncation(
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
) -> None:
    """阻止把分页响应中的当前页误当作完整文档覆盖回数据库。"""
    pagination_enabled, _page_size = _get_document_pagination_settings(current_document)
    if not pagination_enabled:
        return

    current_row_count = len(_extract_document_rows(current_document))
    incoming_row_count = len(_extract_document_rows(incoming_document))
    if incoming_row_count >= current_row_count:
        return

    raise HTTPException(
        status_code=409,
        detail="分页工作表不能用局部文档覆盖整表，请携带 page_patch 保存当前页",
    )


def _normalize_filter_text(value: Any) -> str:
    return _normalize_sheet_text(value)


def _normalize_filter_search_text(value: Any) -> str:
    return _normalize_filter_text(value).lower()


def _read_filter_field(record: dict[str, Any], camel_key: str, snake_key: str | None = None, default: Any = None) -> Any:
    if camel_key in record:
        return record.get(camel_key)
    if snake_key and snake_key in record:
        return record.get(snake_key)
    return default


def _normalize_filter_excluded_values(value: Any) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {_normalize_filter_text(item) for item in value}


def _parse_note_sheet_filter_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if isfinite(float(value)) else None

    text = _normalize_filter_text(value)
    if not text:
        return None

    sign = 1.0
    parenthesized = re.fullmatch(r"\((.*)\)", text)
    if parenthesized:
        sign = -1.0
        text = parenthesized.group(1).strip()

    multiplier = 1.0
    if text.endswith("%"):
        multiplier *= 0.01
        text = text[:-1]
    if text.endswith("万"):
        multiplier *= 10_000
        text = text[:-1]
    elif text.endswith("亿"):
        multiplier *= 100_000_000
        text = text[:-1]

    normalized = re.sub(r"[￥¥,，\s]", "", text)
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)", normalized):
        return None
    return float(normalized) * multiplier * sign


def _parse_note_sheet_filter_date_day(value: Any) -> int | None:
    if isinstance(value, datetime):
        return value.date().toordinal()
    if isinstance(value, date):
        return value.toordinal()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parts = _serial_to_date_parts(float(value))
        return date(parts[0], parts[1], parts[2]).toordinal() if parts else None

    text = _normalize_filter_text(value)
    if not text:
        return None
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        parts = _serial_to_date_parts(float(text))
        return date(parts[0], parts[1], parts[2]).toordinal() if parts else None

    separated = re.match(r"^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?:[ T]+\d{1,2}(?::\d{1,2}(?::\d{1,2})?)?)?$", text)
    if separated:
        try:
            return date(int(separated.group(1)), int(separated.group(2)), int(separated.group(3))).toordinal()
        except ValueError:
            return None

    compact = re.match(r"^(\d{4})(\d{2})(\d{2})(?:\d{2}\d{2}\d{0,2})?$", text)
    if compact:
        try:
            return date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3))).toordinal()
        except ValueError:
            return None
    return None


def _normalize_note_sheet_filter_date(value: Any) -> str:
    day = _parse_note_sheet_filter_date_day(value)
    if day is None:
        return ""
    parsed = date.fromordinal(day)
    return parsed.isoformat()


def _is_column_filter_enabled(column_configs: dict[str, Any], header: str) -> bool:
    config = column_configs.get(header)
    return isinstance(config, dict) and config.get("filter_enabled") is True


def _is_column_filter_option_mode(column_configs: dict[str, Any], header: str) -> bool:
    config = column_configs.get(header)
    return isinstance(config, dict) and config.get("value_mode") == "fixed_options"


def _is_column_filter_date_mode(column_configs: dict[str, Any], header: str) -> bool:
    config = column_configs.get(header)
    return isinstance(config, dict) and config.get("value_type") == "date"


def _is_column_filter_number_mode(column_configs: dict[str, Any], header: str) -> bool:
    config = column_configs.get(header)
    return isinstance(config, dict) and config.get("value_type") in {"number", "percent"}


def _normalize_note_sheet_column_filters(
    column_filters: dict[str, Any],
    *,
    columns: list[str],
    column_configs: dict[str, Any],
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    header_indexes = {header: index for index, header in enumerate(columns)}
    for header, raw_state in column_filters.items():
        if header not in header_indexes or not _is_column_filter_enabled(column_configs, header):
            continue
        state = raw_state if isinstance(raw_state, dict) else {"query": raw_state}
        option_mode = _is_column_filter_option_mode(column_configs, header)
        date_mode = _is_column_filter_date_mode(column_configs, header)
        number_mode = _is_column_filter_number_mode(column_configs, header)
        query = "" if date_mode or number_mode else _normalize_filter_text(state.get("query"))
        excluded_values = _normalize_filter_excluded_values(
            _read_filter_field(state, "excludedValues", "excluded_values", []),
        ) if option_mode else set()
        date_start = _normalize_note_sheet_filter_date(_read_filter_field(state, "dateStart", "date_start", ""))
        date_end = _normalize_note_sheet_filter_date(_read_filter_field(state, "dateEnd", "date_end", ""))
        if date_start and date_end and date_start > date_end:
            date_start, date_end = date_end, date_start
        number_operator = _read_filter_field(state, "numberOperator", "number_operator", "gte")
        if number_operator not in {"eq", "neq", "gt", "gte", "lt", "lte", "between"}:
            number_operator = "gte"
        number_value = _parse_note_sheet_filter_number(_read_filter_field(state, "numberValue", "number_value", ""))
        number_value_to = _parse_note_sheet_filter_number(_read_filter_field(state, "numberValueTo", "number_value_to", ""))
        if number_operator == "between" and number_value is not None and number_value_to is not None and number_value > number_value_to:
            number_value, number_value_to = number_value_to, number_value

        active = (
            bool(query)
            or bool(excluded_values)
            or (date_mode and (bool(date_start) or bool(date_end)))
            or (
                number_mode
                and number_value is not None
                and (number_operator != "between" or number_value_to is not None)
            )
        )
        if not active:
            continue
        normalized.append({
            "header": header,
            "column_index": header_indexes[header],
            "query": query,
            "excluded_values": excluded_values,
            "date_start_day": _parse_note_sheet_filter_date_day(date_start) if date_start else None,
            "date_end_day": _parse_note_sheet_filter_date_day(date_end) if date_end else None,
            "number_operator": number_operator,
            "number_value": number_value,
            "number_value_to": number_value_to,
            "number_mode": number_mode,
        })
    return normalized


def _does_number_match_column_filter(value: float, operator: str, left: float, right: float | None) -> bool:
    if operator == "eq":
        return value == left
    if operator == "neq":
        return value != left
    if operator == "gt":
        return value > left
    if operator == "gte":
        return value >= left
    if operator == "lt":
        return value < left
    if operator == "lte":
        return value <= left
    if operator == "between":
        return right is not None and left <= value <= right
    return True


def _does_row_match_column_filters(
    raw_row: list[Any],
    display_row: list[Any],
    filters: list[dict[str, Any]],
) -> bool:
    for item in filters:
        column_index = int(item["column_index"])
        display_text = _normalize_filter_text(display_row[column_index] if column_index < len(display_row) else "")
        if item["query"] and _normalize_filter_search_text(item["query"]) not in _normalize_filter_search_text(display_text):
            return False
        if display_text in item["excluded_values"]:
            return False
        if item["date_start_day"] is not None or item["date_end_day"] is not None:
            raw_day = _parse_note_sheet_filter_date_day(raw_row[column_index] if column_index < len(raw_row) else "")
            display_day = _parse_note_sheet_filter_date_day(display_text)
            day_value = raw_day if raw_day is not None else display_day
            if day_value is None:
                return False
            if item["date_start_day"] is not None and day_value < item["date_start_day"]:
                return False
            if item["date_end_day"] is not None and day_value > item["date_end_day"]:
                return False
        if item["number_value"] is not None:
            raw_number = _parse_note_sheet_filter_number(raw_row[column_index] if column_index < len(raw_row) else "")
            display_number = _parse_note_sheet_filter_number(display_text)
            number_value = raw_number if raw_number is not None else display_number
            if number_value is None:
                return False
            if not _does_number_match_column_filter(
                number_value,
                item["number_operator"],
                item["number_value"],
                item["number_value_to"],
            ):
                return False
    return True


def _normalize_external_row_filter_program(value: Any) -> dict[str, Any]:
    program = value if isinstance(value, dict) else {}
    rules: list[dict[str, Any]] = []
    for raw_rule in program.get("rules") if isinstance(program.get("rules"), list) else []:
        rule = raw_rule if isinstance(raw_rule, dict) else {}
        action = rule.get("action")
        if action not in {"include", "exclude", "filter"}:
            action = "include"
        matcher = rule.get("matcher") if isinstance(rule.get("matcher"), dict) else {}
        kind = matcher.get("kind")
        if kind not in {"all", "none", "field", "full_text_contains"}:
            kind = "all"
        op = matcher.get("op")
        if op not in {"eq", "neq", "in", "not_in", "contains", "not_contains", "gte", "lte", "between"}:
            op = "contains" if kind == "field" else None
        rules.append({
            "action": action,
            "matcher": {
                "kind": kind,
                "field": matcher.get("field") if isinstance(matcher.get("field"), str) else None,
                "op": op,
                "value": matcher.get("value", ""),
                "values": matcher.get("values") if isinstance(matcher.get("values"), list) else [],
            },
        })
    return {
        "default": program.get("default") if isinstance(program.get("default"), bool) else False,
        "rules": rules,
    }


def _is_external_row_filter_rule_meaningful(rule: dict[str, Any]) -> bool:
    matcher = rule.get("matcher") if isinstance(rule.get("matcher"), dict) else {}
    kind = matcher.get("kind")
    if kind == "none":
        return True
    if kind == "all":
        return rule.get("action") != "include"
    if kind == "full_text_contains":
        return _normalize_filter_text(matcher.get("value")) != ""
    if kind != "field" or not matcher.get("field"):
        return False
    op = matcher.get("op")
    if op in {"between", "in", "not_in"}:
        return any(_normalize_filter_text(item) for item in matcher.get("values") or [])
    return _normalize_filter_text(matcher.get("value")) != ""


def _is_external_row_filter_program_active(program: dict[str, Any]) -> bool:
    return any(_is_external_row_filter_rule_meaningful(rule) for rule in program.get("rules", []))


def _compare_external_filter_values(left: str, right: str) -> int:
    left_number = _parse_note_sheet_filter_number(left)
    right_number = _parse_note_sheet_filter_number(right)
    if left_number is not None and right_number is not None:
        return (left_number > right_number) - (left_number < right_number)

    left_day = _parse_note_sheet_filter_date_day(left)
    right_day = _parse_note_sheet_filter_date_day(right)
    if left_day is not None and right_day is not None:
        return (left_day > right_day) - (left_day < right_day)

    left_text = _normalize_filter_search_text(left)
    right_text = _normalize_filter_search_text(right)
    return (left_text > right_text) - (left_text < right_text)


def _does_external_filter_value_match(text: str, matcher: dict[str, Any]) -> bool:
    op = matcher.get("op") or "contains"
    value = _normalize_filter_text(matcher.get("value"))
    values = [_normalize_filter_text(item) for item in (matcher.get("values") or [])]
    if op == "contains":
        return _normalize_filter_search_text(value) in _normalize_filter_search_text(text)
    if op == "not_contains":
        return _normalize_filter_search_text(value) not in _normalize_filter_search_text(text)
    if op == "eq":
        return text == value
    if op == "neq":
        return text != value
    if op == "in":
        return text in values
    if op == "not_in":
        return text not in values
    if op == "between":
        if len(values) < 2 or not values[0] or not values[1]:
            return True
        return _compare_external_filter_values(text, values[0]) >= 0 and _compare_external_filter_values(text, values[1]) <= 0
    if op == "gte":
        return _compare_external_filter_values(text, value) >= 0
    if op == "lte":
        return _compare_external_filter_values(text, value) <= 0
    return True


def _does_row_match_external_filter_matcher(
    display_row: list[Any],
    *,
    columns: list[str],
    matcher: dict[str, Any],
) -> bool:
    kind = matcher.get("kind")
    if kind == "all":
        return True
    if kind == "none":
        return False
    if kind == "full_text_contains":
        keyword = _normalize_filter_search_text(matcher.get("value"))
        if not keyword:
            return True
        return any(keyword in _normalize_filter_search_text(value) for value in display_row)
    if kind != "field" or not matcher.get("field"):
        return True
    field = _normalize_filter_text(matcher.get("field"))
    try:
        column_index = columns.index(field)
    except ValueError:
        return True
    text = _normalize_filter_text(display_row[column_index] if column_index < len(display_row) else "")
    return _does_external_filter_value_match(text, matcher)


def _does_row_match_external_filter_program(
    display_row: list[Any],
    *,
    columns: list[str],
    program: dict[str, Any],
) -> bool:
    decision = bool(program.get("default"))
    for rule in program.get("rules", []):
        if not _is_external_row_filter_rule_meaningful(rule):
            continue
        matcher = rule.get("matcher") if isinstance(rule.get("matcher"), dict) else {}
        matched = _does_row_match_external_filter_matcher(display_row, columns=columns, matcher=matcher)
        action = rule.get("action")
        if action == "filter":
            decision = decision and matched
        elif action == "exclude":
            decision = decision and not matched
        else:
            decision = decision or matched
    return decision


def _build_filtered_paged_document(
    document_json: dict[str, Any],
    *,
    page: int,
    page_size: int,
    column_filters: dict[str, Any],
    row_filter_programs: list[dict[str, Any]],
    assume_normalized: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized = document_json if assume_normalized else _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    column_configs = normalized.get("column_configs")
    column_configs = column_configs if isinstance(column_configs, dict) else {}
    all_rows = _extract_document_rows(normalized)
    data_start_row = _normalize_document_data_start_row(normalized)
    text_grid = _build_table_text_grid(normalized, columns=columns, rows=all_rows)
    text_rows = text_grid[data_start_row:data_start_row + len(all_rows)]
    active_column_filters = _normalize_note_sheet_column_filters(
        column_filters,
        columns=columns,
        column_configs=column_configs,
    )
    active_row_filter_programs = [
        program
        for program in (_normalize_external_row_filter_program(item) for item in row_filter_programs)
        if _is_external_row_filter_program_active(program)
    ]

    filtered_indexes: list[int] = []
    for row_index, row in enumerate(all_rows):
        raw_row = _normalize_sheet_row(row, len(columns))
        display_row = _normalize_sheet_row(text_rows[row_index] if row_index < len(text_rows) else raw_row, len(columns))
        if not _does_row_match_column_filters(raw_row, display_row, active_column_filters):
            continue
        if any(
            not _does_row_match_external_filter_program(display_row, columns=columns, program=program)
            for program in active_row_filter_programs
        ):
            continue
        filtered_indexes.append(row_index)

    safe_page_size = _normalize_page_size(page_size)
    actual_page_count = max(1, ceil(len(filtered_indexes) / safe_page_size) if filtered_indexes else 1)
    safe_page = min(max(int(page or 1), 1), actual_page_count)
    row_offset = min((safe_page - 1) * safe_page_size, len(filtered_indexes))
    page_row_indexes = filtered_indexes[row_offset:row_offset + safe_page_size]
    page_rows = [all_rows[index] for index in page_row_indexes]
    page_document = _slice_paged_document_row_metadata(
        normalized,
        page_rows=page_rows,
        page_data_indexes=page_row_indexes,
    )
    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        prefix_count = min(data_start_row, len(grid_rows))
        page_document["grid_rows"] = [*grid_rows[:prefix_count], *page_rows]

    return (
        page_document,
        {
            "page": safe_page,
            "page_size": safe_page_size,
            "total_rows": len(filtered_indexes),
            "unfiltered_total_rows": len(all_rows),
            "page_count": actual_page_count,
            "row_offset": row_offset,
            "loaded_row_count": len(page_rows),
            "row_indexes": page_row_indexes,
        },
    )


def _build_workspace_pagination(
    *,
    page_patch: NoteSheetPagePatchRequest,
    total_rows: int,
    current_row_count: int,
) -> NoteSheetPaginationResponse:
    safe_page_size = _normalize_page_size(page_patch.page_size)
    actual_page_count = max(1, ceil(total_rows / safe_page_size) if total_rows else 1)
    display_page = max(int(page_patch.page or 1), 1)
    return NoteSheetPaginationResponse(
        page=display_page,
        page_size=safe_page_size,
        total_rows=total_rows,
        page_count=max(actual_page_count, display_page),
        row_offset=min(int(page_patch.row_offset or 0), total_rows),
        loaded_row_count=max(current_row_count, 0),
    )


def _remove_orphan_document_entity_cells(document_json: dict[str, Any]) -> dict[str, Any]:
    entity_cells = _extract_document_entity_cells(document_json)
    if not entity_cells:
        return document_json

    row_ids = {
        row_id
        for row_id in (_get_document_entity_row_id(row) for row in _extract_document_entity_rows(document_json))
        if row_id
    }
    next_entity_cells = {
        row_id: cells
        for row_id, cells in entity_cells.items()
        if row_id in row_ids
    }
    if len(next_entity_cells) == len(entity_cells):
        return document_json

    next_document = dict(document_json)
    next_document["entity_cells"] = next_entity_cells
    return next_document


def _coerce_document_entity_row(row: Any, *, fallback_id: str, kind: str) -> dict[str, Any]:
    if isinstance(row, dict):
        coerced = dict(row)
        coerced["id"] = str(coerced.get("id") or fallback_id).strip() or fallback_id
        coerced["kind"] = str(coerced.get("kind") or kind).strip() or kind
        return coerced
    return {"id": fallback_id, "kind": kind}


def _merge_paged_entity_model(
    next_document: dict[str, Any],
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
    *,
    target_data_indexes: list[int],
    merged_row_count: int,
) -> None:
    current_entity_rows = _extract_document_entity_rows(current_document)
    incoming_entity_rows = _extract_document_entity_rows(incoming_document)
    current_entity_cells = _extract_document_entity_cells(current_document)
    incoming_entity_cells = _extract_document_entity_cells(incoming_document)
    if not (current_entity_rows or incoming_entity_rows or current_entity_cells or incoming_entity_cells):
        return

    data_start_row = _normalize_document_data_start_row(next_document)
    merged_entity_rows: list[dict[str, Any]] = []
    for row_index in range(data_start_row):
        source_row = (
            incoming_entity_rows[row_index]
            if row_index < len(incoming_entity_rows)
            else current_entity_rows[row_index]
            if row_index < len(current_entity_rows)
            else None
        )
        merged_entity_rows.append(
            _coerce_document_entity_row(
                source_row,
                fallback_id=f"header_{row_index + 1}",
                kind="field" if row_index == max(0, data_start_row - 1) else "header_group",
            )
        )

    for row_index in range(merged_row_count):
        source_index = data_start_row + row_index
        source_row = current_entity_rows[source_index] if source_index < len(current_entity_rows) else None
        merged_entity_rows.append(
            _coerce_document_entity_row(source_row, fallback_id=f"row_{row_index + 1}", kind="data")
        )

    for local_index, target_index in enumerate(target_data_indexes):
        if target_index < 0 or target_index >= merged_row_count:
            continue
        incoming_index = data_start_row + local_index
        source_row = incoming_entity_rows[incoming_index] if incoming_index < len(incoming_entity_rows) else None
        merged_entity_rows[data_start_row + target_index] = _coerce_document_entity_row(
            source_row,
            fallback_id=f"row_{target_index + 1}",
            kind="data",
        )

    next_entity_cells = dict(current_entity_cells)
    for row_index in range(data_start_row):
        target_row_id = _get_document_entity_row_id(merged_entity_rows[row_index])
        incoming_row_id = _get_document_entity_row_id(incoming_entity_rows[row_index]) if row_index < len(incoming_entity_rows) else ""
        current_row_id = _get_document_entity_row_id(current_entity_rows[row_index]) if row_index < len(current_entity_rows) else ""
        source_row_id = incoming_row_id if incoming_row_id in incoming_entity_cells else current_row_id
        source_cells = (
            incoming_entity_cells.get(source_row_id)
            if source_row_id == incoming_row_id
            else current_entity_cells.get(source_row_id)
        )
        if isinstance(source_cells, dict) and target_row_id:
            next_entity_cells[target_row_id] = source_cells

    for local_index, target_index in enumerate(target_data_indexes):
        if target_index < 0 or target_index >= merged_row_count:
            continue
        incoming_index = data_start_row + local_index
        target_index_with_header = data_start_row + target_index
        target_row_id = _get_document_entity_row_id(merged_entity_rows[target_index_with_header])
        incoming_row_id = (
            _get_document_entity_row_id(incoming_entity_rows[incoming_index])
            if incoming_index < len(incoming_entity_rows)
            else ""
        )
        current_row_id = (
            _get_document_entity_row_id(current_entity_rows[target_index_with_header])
            if target_index_with_header < len(current_entity_rows)
            else ""
        )
        if current_row_id and current_row_id != target_row_id:
            next_entity_cells.pop(current_row_id, None)
        if incoming_row_id in incoming_entity_cells and target_row_id:
            next_entity_cells[target_row_id] = incoming_entity_cells[incoming_row_id]
        elif target_row_id:
            next_entity_cells.pop(target_row_id, None)

    next_document["entity_rows"] = merged_entity_rows
    next_document["entity_cells"] = next_entity_cells


def _extract_document_cell_meta(document_json: dict[str, Any]) -> dict[str, Any]:
    cell_meta = document_json.get("cell_meta")
    return dict(cell_meta) if isinstance(cell_meta, dict) else {}


def _get_document_grid_cell_value(document_json: dict[str, Any], row_index: int, column_index: int) -> Any:
    if row_index < 0 or column_index < 0:
        return ""

    columns = _normalize_document_columns(document_json)
    column_count = len(columns)
    if column_index >= column_count:
        return ""

    grid_rows = _extract_document_grid_rows(document_json)
    if row_index < len(grid_rows):
        return _normalize_sheet_row(grid_rows[row_index], column_count)[column_index]

    data_start_row = _normalize_document_data_start_row(document_json)
    data_row_index = row_index - data_start_row
    rows = _extract_document_rows(document_json)
    if 0 <= data_row_index < len(rows):
        return _extract_row_cell_value(rows[data_row_index], column_index, columns)
    return ""


def _remove_rich_text_from_meta_entry(entry: Any) -> Any:
    if not isinstance(entry, dict):
        return entry
    if "rich_text" not in entry and entry.get("cell_type") != "rich_text":
        return entry
    next_entry = dict(entry)
    if next_entry.get("cell_type") == "rich_text":
        next_entry.pop("cell_type", None)
    next_entry.pop("rich_text", None)
    return next_entry or None


def _strip_formula_cell_rich_text(document_json: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    changed = False

    cell_meta = _extract_document_cell_meta(normalized)
    if cell_meta:
        next_cell_meta: dict[str, Any] = {}
        for key, entry in cell_meta.items():
            position = _parse_cell_meta_key(key)
            if position is None:
                next_cell_meta[key] = entry
                continue
            row_index, column_index = position
            if _is_formula_expression(_get_document_grid_cell_value(normalized, row_index, column_index)):
                next_entry = _remove_rich_text_from_meta_entry(entry)
                changed = changed or next_entry is not entry
                if next_entry is not None:
                    next_cell_meta[key] = next_entry
                continue
            next_cell_meta[key] = entry
        if next_cell_meta != cell_meta:
            normalized["cell_meta"] = next_cell_meta
            changed = True

    entity_cells = _extract_document_entity_cells(normalized)
    entity_rows = _extract_document_entity_rows(normalized)
    entity_columns = _extract_document_entity_columns(normalized)
    if entity_cells and entity_rows and entity_columns:
        next_entity_cells = dict(entity_cells)
        for row_index, row in enumerate(entity_rows):
            if not isinstance(row, dict):
                continue
            row_id = str(row.get("id") or "")
            if not row_id or not isinstance(next_entity_cells.get(row_id), dict):
                continue
            source_row_cells = next_entity_cells[row_id]
            next_row_cells = dict(source_row_cells)
            for column_index, column in enumerate(entity_columns):
                if not isinstance(column, dict):
                    continue
                column_id = str(column.get("id") or "")
                entry = next_row_cells.get(column_id)
                if not isinstance(entry, dict) or ("rich_text" not in entry and entry.get("cell_type") != "rich_text"):
                    continue
                value = entry.get("value", _get_document_grid_cell_value(normalized, row_index, column_index))
                if not _is_formula_expression(value):
                    continue
                next_entry = _remove_rich_text_from_meta_entry(entry)
                if next_entry is None:
                    next_row_cells.pop(column_id, None)
                else:
                    next_row_cells[column_id] = next_entry
                changed = True
            if next_row_cells:
                next_entity_cells[row_id] = next_row_cells
            else:
                next_entity_cells.pop(row_id, None)
        if next_entity_cells != entity_cells:
            normalized["entity_cells"] = next_entity_cells
            changed = True

    return normalized if changed else document_json


def _merge_paged_cell_meta_by_rows(
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
    *,
    target_data_indexes: list[int],
    source_data_indexes: list[int],
    deleted_data_indexes: list[int],
) -> dict[str, Any] | None:
    has_cell_meta = isinstance(current_document.get("cell_meta"), dict) or isinstance(incoming_document.get("cell_meta"), dict)
    if not has_cell_meta:
        return None

    current_meta = _extract_document_cell_meta(current_document)
    incoming_meta = _extract_document_cell_meta(incoming_document)

    data_start_row = _normalize_document_data_start_row(current_document)
    deleted_indexes = sorted({index for index in deleted_data_indexes if index >= 0})
    replacement_pairs = [
        (target_index, source_index)
        for target_index, source_index in zip(target_data_indexes, source_data_indexes)
        if target_index >= 0 and source_index >= 0
    ]
    replacement_target_rows = {data_start_row + target_index for target_index, _source_index in replacement_pairs}
    replacement_source_rows = {data_start_row + source_index for _target_index, source_index in replacement_pairs}

    next_meta: dict[str, Any] = {}
    for key, value in current_meta.items():
        position = _parse_cell_meta_key(key)
        if position is None:
            continue
        row, column = position
        if row < data_start_row:
            next_meta[key] = value
            continue
        data_index = row - data_start_row
        if data_index in deleted_indexes:
            continue
        shifted_data_index = data_index - sum(1 for deleted_index in deleted_indexes if deleted_index < data_index)
        shifted_row = data_start_row + shifted_data_index
        if shifted_row in replacement_target_rows:
            continue
        next_meta[f"{shifted_row}:{column}"] = value

    for key, value in incoming_meta.items():
        position = _parse_cell_meta_key(key)
        if position is None:
            continue
        row, column = position
        if row < data_start_row:
            next_meta[key] = value
            continue
        if row not in replacement_source_rows:
            continue
        for target_index, source_index in replacement_pairs:
            if row == data_start_row + source_index:
                next_meta[f"{data_start_row + target_index}:{column}"] = value
                break

    return next_meta


def _merge_paged_document(
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
    page_patch: NoteSheetPagePatchRequest,
) -> dict[str, Any]:
    normalized_current = _normalize_document_json(current_document)
    normalized_incoming = _normalize_document_json(incoming_document)

    current_rows = _extract_document_rows(normalized_current)
    incoming_rows = _extract_document_rows(normalized_incoming)
    current_row_ids = list(normalized_current.get("row_ids")) if isinstance(normalized_current.get("row_ids"), list) else []
    incoming_row_ids = list(normalized_incoming.get("row_ids")) if isinstance(normalized_incoming.get("row_ids"), list) else []
    row_indexes = [
        int(index)
        for index in page_patch.row_indexes
        if isinstance(index, int) and 0 <= int(index) < len(current_rows)
    ]
    deleted_row_indexes = sorted({
        int(index)
        for index in page_patch.deleted_row_indexes
        if isinstance(index, int) and 0 <= int(index) < len(current_rows)
    })
    if row_indexes or deleted_row_indexes:
        if len(row_indexes) != len(incoming_rows) or len(set(row_indexes)) != len(row_indexes):
            raise HTTPException(status_code=409, detail="筛选分页保存需要保持行数一致")
        if set(row_indexes).intersection(deleted_row_indexes):
            raise HTTPException(status_code=409, detail="筛选分页保存的更新行和删除行不能重叠")
        merged_rows = list(current_rows)
        for source_index, incoming_row in zip(row_indexes, incoming_rows):
            merged_rows[source_index] = incoming_row
        for deleted_index in sorted(deleted_row_indexes, reverse=True):
            del merged_rows[deleted_index]
        mapped_row_indexes = [
            source_index - sum(1 for deleted_index in deleted_row_indexes if deleted_index < source_index)
            for source_index in row_indexes
        ]
        next_document = {
            **normalized_current,
            **{
                key: value
                for key, value in normalized_incoming.items()
                if key not in {"rows", "row_ids", "grid_rows", "entity_rows", "entity_cells", "cell_meta"}
            },
            "rows": merged_rows,
        }
        if current_row_ids or incoming_row_ids:
            merged_row_ids = [str(value) for value in current_row_ids[:len(current_rows)]]
            if len(merged_row_ids) < len(current_rows):
                merged_row_ids.extend([""] * (len(current_rows) - len(merged_row_ids)))
            for incoming_offset, target_index in enumerate(row_indexes):
                if incoming_offset < len(incoming_row_ids) and 0 <= target_index < len(merged_row_ids):
                    merged_row_ids[target_index] = str(incoming_row_ids[incoming_offset])
            for deleted_index in sorted(deleted_row_indexes, reverse=True):
                if 0 <= deleted_index < len(merged_row_ids):
                    del merged_row_ids[deleted_index]
            next_document["row_ids"] = merged_row_ids
        merged_cell_meta = _merge_paged_cell_meta_by_rows(
            normalized_current,
            normalized_incoming,
            target_data_indexes=mapped_row_indexes,
            source_data_indexes=row_indexes,
            deleted_data_indexes=deleted_row_indexes,
        )
        if merged_cell_meta is not None:
            next_document["cell_meta"] = merged_cell_meta
        current_grid_rows = _extract_document_grid_rows(normalized_current)
        incoming_grid_rows = _extract_document_grid_rows(normalized_incoming)
        if current_grid_rows or incoming_grid_rows:
            data_start_row = _normalize_document_data_start_row(next_document)
            source_grid_rows = incoming_grid_rows or current_grid_rows
            next_document["grid_rows"] = [*source_grid_rows[:data_start_row], *merged_rows]
        entity_current_document = _delete_document_entity_data_rows(
            normalized_current,
            set(deleted_row_indexes),
        )
        _merge_paged_entity_model(
            next_document,
            entity_current_document,
            normalized_incoming,
            target_data_indexes=mapped_row_indexes,
            merged_row_count=len(merged_rows),
        )
        return next_document

    row_offset = min(max(int(page_patch.row_offset or 0), 0), len(current_rows))
    loaded_row_count = max(int(page_patch.loaded_row_count or 0), 0)
    tail_start = min(row_offset + loaded_row_count, len(current_rows))

    merged_rows = [
        *current_rows[:row_offset],
        *incoming_rows,
        *current_rows[tail_start:],
    ]
    next_document = {
        **normalized_current,
            **{
                key: value
                for key, value in normalized_incoming.items()
                if key not in {"rows", "row_ids", "grid_rows", "entity_rows", "entity_cells", "cell_meta"}
            },
            "rows": merged_rows,
        }
    if current_row_ids or incoming_row_ids:
        next_document["row_ids"] = [
            *[str(value) for value in current_row_ids[:row_offset]],
            *[str(value) for value in incoming_row_ids[:len(incoming_rows)]],
            *[str(value) for value in current_row_ids[tail_start:len(current_rows)]],
        ]
    replacement_indexes = list(range(row_offset, row_offset + len(incoming_rows)))
    deleted_indexes = list(range(row_offset + len(incoming_rows), tail_start))
    merged_cell_meta = _merge_paged_cell_meta_by_rows(
        normalized_current,
        normalized_incoming,
        target_data_indexes=replacement_indexes,
        source_data_indexes=replacement_indexes,
        deleted_data_indexes=deleted_indexes,
    )
    if merged_cell_meta is not None:
        next_document["cell_meta"] = merged_cell_meta
    current_grid_rows = _extract_document_grid_rows(normalized_current)
    incoming_grid_rows = _extract_document_grid_rows(normalized_incoming)
    if current_grid_rows or incoming_grid_rows:
        data_start_row = _normalize_document_data_start_row(next_document)
        source_grid_rows = incoming_grid_rows or current_grid_rows
        next_document["grid_rows"] = [*source_grid_rows[:data_start_row], *merged_rows]
    _merge_paged_entity_model(
        next_document,
        normalized_current,
        normalized_incoming,
        target_data_indexes=replacement_indexes,
        merged_row_count=len(merged_rows),
    )
    return next_document


def _normalize_restricted_cell_value(value: Any) -> str:
    value = _extract_cell_value(value)
    return "" if value is None else str(value)


RESTRICTED_DATA_UPDATE_STRUCTURAL_KEYS = (
    "schema_version",
    "data_start_row",
    "field_row_index",
    "merged_cells",
    "formula_reference_origin",
    "header_groups",
    "entity_columns",
    "row_ids",
    "column_ids",
    "column_widths",
    "view_settings",
)


def _apply_restricted_data_column_update(
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
    editable_columns: list[int],
) -> dict[str, Any]:
    current_normalized = _normalize_document_json(current_document)
    incoming_normalized = _normalize_document_json(incoming_document)
    current_columns = _normalize_document_columns(current_normalized)
    incoming_columns = _normalize_document_columns(incoming_normalized)
    if incoming_columns != current_columns:
        raise HTTPException(status_code=403, detail="游客只能编辑开放列，不能修改表格结构")

    for key in RESTRICTED_DATA_UPDATE_STRUCTURAL_KEYS:
        if current_normalized.get(key) != incoming_normalized.get(key):
            raise HTTPException(status_code=403, detail="游客只能编辑开放列，不能修改表格结构")

    allowed_columns = {
        int(index)
        for index in editable_columns
        if 0 <= int(index) < len(current_columns)
    }
    if not allowed_columns:
        raise HTTPException(status_code=403, detail="没有该资源权限")

    current_rows = _extract_document_rows(current_normalized)
    incoming_rows = _extract_document_rows(incoming_normalized)
    if len(current_rows) != len(incoming_rows):
        raise HTTPException(status_code=403, detail="游客只能编辑开放列，不能新增或删除行")

    next_rows: list[Any] = []
    column_count = len(current_columns)
    for row_index, current_row in enumerate(current_rows):
        incoming_row = incoming_rows[row_index]
        current_cells = _normalize_sheet_row(current_row, column_count)
        incoming_cells = _normalize_sheet_row(incoming_row, column_count)
        for column_index in range(column_count):
            if column_index in allowed_columns:
                continue
            if _normalize_restricted_cell_value(incoming_cells[column_index]) != _normalize_restricted_cell_value(current_cells[column_index]):
                raise HTTPException(status_code=403, detail="游客只能编辑开放列")

        next_row = current_row
        for column_index in sorted(allowed_columns):
            next_row = _set_row_cell_value(next_row, current_columns, column_index, incoming_cells[column_index])
        next_rows.append(next_row)

    return _replace_document_data_rows(current_normalized, next_rows)


def _normalize_title(value: str | None, *, default_value: str) -> str:
    normalized = str(value or "").strip()
    return normalized or default_value


def _extract_sort_cell_text(row: Any, column_index: int, columns: list[Any]) -> str:
    if isinstance(row, list):
        raw_value = row[column_index] if column_index < len(row) else ""
    elif isinstance(row, dict):
        column_key = str(columns[column_index]) if column_index < len(columns) else ""
        raw_value = row.get(column_key, "")
    else:
        raw_value = ""
    raw_value = _extract_cell_value(raw_value)
    return "" if raw_value is None else str(raw_value).strip()


def _normalize_column_option_value(value: Any) -> str:
    return _normalize_sheet_text(value)


def _get_column_option_label(value: str) -> str:
    return value or "(空白)"


def _build_note_sheet_column_options_response(
    document: SheetDocument,
    *,
    column_index: int,
) -> NoteSheetColumnOptionsResponse:
    normalized = _normalize_document_json(dict(document.document_json or {}))
    columns = _normalize_document_columns(normalized)
    if column_index < 0 or column_index >= len(columns):
        raise HTTPException(status_code=400, detail="列索引超出范围")

    rows = _extract_document_rows(normalized)
    data_start_row = _normalize_document_data_start_row(normalized)
    text_grid = _build_table_text_grid(normalized, columns=columns, rows=rows)
    text_rows = text_grid[data_start_row: data_start_row + len(rows)]

    counts: dict[str, int] = {}
    for row in text_rows:
        cells = _normalize_sheet_row(row, len(columns))
        value = _normalize_column_option_value(cells[column_index])
        counts[value] = counts.get(value, 0) + 1

    options = [
        NoteSheetColumnOptionItemResponse(
            value=value,
            label=_get_column_option_label(value),
            count=count,
        )
        for value, count in counts.items()
    ]
    options.sort(key=lambda item: (-item.count, item.label))

    return NoteSheetColumnOptionsResponse(
        column_index=column_index,
        header=columns[column_index],
        total_rows=len(rows),
        options=options,
    )


def _extract_row_cell_value(row: Any, column_index: int, columns: list[Any]) -> Any:
    if isinstance(row, list):
        return _extract_cell_value(row[column_index]) if column_index < len(row) else ""
    if isinstance(row, dict):
        column_key = str(columns[column_index]) if column_index < len(columns) else ""
        return _extract_cell_value(row.get(column_key, ""))
    return ""


def _parse_percent_sort_value(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = "" if value is None else str(value).strip()
    percent_match = re.fullmatch(r"([-+]?(?:\d+(?:\.\d+)?|\.\d+))%", text)
    if percent_match:
        return float(percent_match.group(1)) / 100
    return _parse_number_sort_value(value)


def _remap_patch_rows_formula_references(
    document_json: dict[str, Any],
    rows: list[Any],
    columns: list[Any],
    row_index_map: dict[int, int | None],
) -> list[Any]:
    """Keep A1 references attached to moved data rows, as spreadsheets do.

    Row-local formulas (for example the attendance summary ``=L11*M11``)
    otherwise keep pointing at the old position and silently read a
    neighbouring course after a row insert, delete or drag.
    """
    offset = _get_formula_reference_row_offset(document_json)
    return [
        _remap_row_formula_cell_references(
            row, columns=columns, row_index_map=row_index_map, row_index_offset=offset,
        )
        for row in rows
    ]


def _course_workbook_sheet_order(sheet_key: Any, fallback: int) -> int:
    return COURSE_WORKBOOK_SHEET_ORDER.get(_normalize_sheet_text(sheet_key), int(fallback))


def _normalize_excel_import_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _normalize_excel_import_cell_for_column(column: str, value: Any) -> str:
    normalized_value = _normalize_excel_import_cell(value)
    return (
        _strip_legacy_text_prefix(normalized_value)
        if column in NOTE_SHEET_LEGACY_TEXT_PREFIX_STRIP_COLUMNS
        else normalized_value
    )


def _compact_action_token(value: Any) -> str:
    return re.sub(r"\s+", "", _normalize_sheet_text(value)).lower()


def _is_legacy_action_text(value: Any, tokens: tuple[str, ...]) -> bool:
    action_tokens = {_compact_action_token(token) for token in tokens}
    return _compact_action_token(value) in action_tokens


def _is_legacy_excel_import_action_text(value: Any) -> bool:
    return _is_legacy_action_text(value, NOTE_SHEET_EXCEL_IMPORT_ACTION_TOKENS)


def _sheet_row_has_legacy_excel_import_action(row: Any) -> bool:
    values = row if isinstance(row, list) else list(row.values()) if isinstance(row, dict) else [row]
    return any(_is_legacy_excel_import_action_text(value) for value in values)


def _cell_meta_has_excel_import_action(meta: Any) -> bool:
    if not isinstance(meta, dict):
        return False
    action = meta.get("action")
    if action == NOTE_SHEET_CELL_ACTION_EXCEL_IMPORT_RESET:
        return True
    if not isinstance(action, dict):
        return False
    return _normalize_sheet_text(action.get("type") or action.get("name")) == NOTE_SHEET_CELL_ACTION_EXCEL_IMPORT_RESET


def _find_excel_import_action_data_row(
    document_json: dict[str, Any],
    rows: list[list[Any]],
    *,
    action_document_row: int | None = None,
    action_column: int | None = None,
) -> int | None:
    data_start_row = _normalize_document_data_start_row(document_json)
    column_count = len(_normalize_document_columns(document_json))
    cell_meta = document_json.get("cell_meta")

    def is_valid_action_cell(document_row: int, column_index: int | None) -> bool:
        if column_index is None or column_index < 0 or column_index >= column_count:
            return False
        meta = cell_meta.get(f"{document_row}:{column_index}") if isinstance(cell_meta, dict) else None
        if _cell_meta_has_excel_import_action(meta):
            return True
        data_row_index = document_row - data_start_row
        if data_row_index < 0:
            grid_rows = _extract_document_grid_rows(document_json)
            if 0 <= document_row < len(grid_rows):
                return _is_legacy_excel_import_action_text(_normalize_sheet_row(grid_rows[document_row], column_count)[column_index])
            return False
        if data_row_index >= len(rows):
            return False
        return _is_legacy_excel_import_action_text(rows[data_row_index][column_index])

    if action_document_row is not None or action_column is not None:
        if action_document_row is None or action_column is None:
            raise HTTPException(status_code=400, detail="导入按钮坐标不完整")
        if is_valid_action_cell(action_document_row, action_column):
            return action_document_row - data_start_row
        raise HTTPException(status_code=400, detail="当前单元格不是导入 Excel 按钮")

    if isinstance(cell_meta, dict):
        action_positions: list[tuple[int, int]] = []
        for key, meta in cell_meta.items():
            parsed = _parse_cell_meta_key(key)
            if parsed is None or not _cell_meta_has_excel_import_action(meta):
                continue
            row_index, column_index = parsed
            if row_index >= 0 and 0 <= column_index < column_count:
                action_positions.append((row_index, column_index))
        for row_index, column_index in sorted(action_positions):
            data_row_index = row_index - data_start_row
            if data_row_index < 0:
                return data_row_index
            if 0 <= data_row_index < len(rows) and 0 <= column_index < column_count:
                return data_row_index

    grid_rows = _extract_document_grid_rows(document_json)
    for index, row in enumerate(grid_rows[:data_start_row]):
        if _sheet_row_has_legacy_excel_import_action(row):
            return index - data_start_row

    for index, row in enumerate(rows):
        if _sheet_row_has_legacy_excel_import_action(row):
            return index
    return None


def _get_excel_import_preserved_data_rows(
    document_json: dict[str, Any],
    *,
    action_document_row: int | None = None,
    action_column: int | None = None,
) -> list[list[Any]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    action_data_row = _find_excel_import_action_data_row(
        normalized,
        rows,
        action_document_row=action_document_row,
        action_column=action_column,
    )
    return rows[: max(action_data_row + 1, 0)] if action_data_row is not None else []


def _filter_cell_meta_for_document_row_prefix(cell_meta: Any, *, max_document_row: int, column_count: int) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}
    filtered: dict[str, Any] = {}
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            continue
        row_index, column_index = parsed
        if 0 <= row_index < max_document_row and 0 <= column_index < column_count:
            filtered[str(key)] = meta
    return filtered


def _filter_merged_cells_for_document_row_prefix(merged_cells: Any, *, max_document_row: int, column_count: int) -> list[Any]:
    if not isinstance(merged_cells, list):
        return []
    filtered: list[Any] = []
    for item in merged_cells:
        if not isinstance(item, dict):
            continue
        try:
            row = int(item.get("row") or 0)
            col = int(item.get("col") or 0)
            rowspan = max(int(item.get("rowspan") or 1), 1)
            colspan = max(int(item.get("colspan") or 1), 1)
        except (TypeError, ValueError):
            continue
        if row < 0 or col < 0 or col >= column_count:
            continue
        if row + rowspan <= max_document_row:
            filtered.append({"row": row, "col": col, "rowspan": rowspan, "colspan": min(colspan, column_count - col)})
    return filtered


def _replace_document_rows_for_excel_import(
    document_json: dict[str, Any],
    import_rows: list[list[Any]],
    *,
    extra_columns: list[str] | None = None,
    action_document_row: int | None = None,
    action_column: int | None = None,
) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    normalized, _appended_columns = _append_document_extra_columns_for_excel_import(normalized, extra_columns or [])
    columns = _normalize_document_columns(normalized)
    column_count = len(columns)
    preserved_rows = _get_excel_import_preserved_data_rows(
        normalized,
        action_document_row=action_document_row,
        action_column=action_column,
    )
    normalized_import_rows = [_normalize_sheet_row(row, column_count) for row in import_rows]
    if _is_registration_append_sheet(columns):
        normalized_import_rows = _normalize_registration_import_sequences(
            preserved_rows,
            normalized_import_rows,
            columns,
            append_mode=False,
        )
    next_document = _replace_document_data_rows(normalized, [*preserved_rows, *normalized_import_rows])

    data_start_row = _normalize_document_data_start_row(next_document)
    max_preserved_document_row = data_start_row + len(preserved_rows)
    next_document["cell_meta"] = _filter_cell_meta_for_document_row_prefix(
        next_document.get("cell_meta"),
        max_document_row=max_preserved_document_row,
        column_count=column_count,
    )
    next_document["merged_cells"] = _filter_merged_cells_for_document_row_prefix(
        next_document.get("merged_cells"),
        max_document_row=max_preserved_document_row,
        column_count=column_count,
    )
    next_document = _filter_entity_model_for_document_row_prefix(
        next_document,
        max_document_row=max_preserved_document_row,
    )
    if _is_registration_append_sheet(columns):
        next_document = _repair_registration_sequence_column_config(next_document)
    return next_document, len(preserved_rows)


def _apply_registration_tracking_values_to_row(
    row: list[Any],
    columns: list[str],
    *,
    now: date | None = None,
) -> bool:
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN)
    status_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN)
    deadline_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN)
    frozen_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN)
    if group_index < 0 and status_index < 0 and deadline_index < 0 and frozen_at_index < 0:
        return False

    submitted_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN)
    submitted_at = (
        _parse_registration_submitted_at_datetime(row[submitted_at_index])
        if submitted_at_index >= 0
        else None
    )
    current_date = now or date.today()
    current_datetime = datetime.combine(current_date, datetime.now().time()) if now is not None else datetime.now()
    changed = False

    def set_cell(column_index: int, value: str) -> None:
        nonlocal changed
        if column_index < 0 or column_index >= len(row):
            return
        if _normalize_sheet_text(row[column_index]) == value:
            return
        row[column_index] = value
        changed = True

    if submitted_at is None:
        set_cell(group_index, "")
        set_cell(status_index, "")
        set_cell(deadline_index, "")
        set_cell(frozen_at_index, "")
        return changed

    submitted_date = submitted_at.date()
    archived = submitted_date < _registration_cutoff_date(current_date)
    set_cell(group_index, NOTE_SHEET_REGISTRATION_FROZEN_GROUP if archived else NOTE_SHEET_REGISTRATION_ACTIVE_GROUP)
    set_cell(status_index, NOTE_SHEET_REGISTRATION_FROZEN_STATUS if archived else NOTE_SHEET_REGISTRATION_ACTIVE_STATUS)
    set_cell(deadline_index, _format_registration_tracking_date(_add_registration_months(submitted_date, 2)))
    if archived:
        if frozen_at_index >= 0 and not _normalize_sheet_text(row[frozen_at_index]):
            set_cell(frozen_at_index, _format_registration_tracking_datetime(current_datetime))
    else:
        set_cell(frozen_at_index, "")
    return changed


def _registration_submitted_at_sort_parts(value: Any) -> tuple[int, int] | None:
    submitted_at = _parse_registration_submitted_at_datetime(value)
    if submitted_at is None:
        return None
    return submitted_at.date().toordinal(), (
        submitted_at.hour * 3600
        + submitted_at.minute * 60
        + submitted_at.second
    )


def _registration_dynamic_group_sort_key(
    row: list[Any],
    columns: list[str],
    source_index: int,
    *,
    now: date | None = None,
) -> tuple[Any, ...]:
    submitted_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN)
    submitted_parts = (
        _registration_submitted_at_sort_parts(row[submitted_at_index])
        if submitted_at_index >= 0
        else None
    )
    if submitted_parts is None:
        return 0, 1, source_index

    day, second = submitted_parts
    if day >= _registration_cutoff_date(now).toordinal():
        return 0, 0, day, second, source_index
    return 1, 0, -day, -second, source_index


def _apply_registration_archived_row_styles(
    document_json: dict[str, Any],
    *,
    now: date | None = None,
) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    if not rows or not _is_registration_append_sheet(columns):
        return normalized

    data_start_row = _normalize_document_data_start_row(normalized)
    cell_meta = dict(normalized.get("cell_meta")) if isinstance(normalized.get("cell_meta"), dict) else {}
    changed = False

    for data_row_index, row in enumerate(rows):
        document_row = data_start_row + data_row_index
        archived = _is_archived_registration_row(row, columns, now=now)
        for column_index in range(len(columns)):
            key = f"{document_row}:{column_index}"
            current_meta = cell_meta.get(key)
            next_meta = dict(current_meta) if isinstance(current_meta, dict) else {}
            current_style = next_meta.get("style")
            next_style = dict(current_style) if isinstance(current_style, dict) else {}
            if archived:
                if (
                    next_style.get("background_color") == NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND
                    and next_style.get("text_color") == NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT
                ):
                    continue
                next_style["background_color"] = NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND
                next_style["text_color"] = NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT
                next_meta["style"] = next_style
                cell_meta[key] = next_meta
                changed = True
                continue

            if not _is_registration_archived_style(next_style):
                continue
            next_style.pop("background_color", None)
            next_style.pop("text_color", None)
            if next_style:
                next_meta["style"] = next_style
            else:
                next_meta.pop("style", None)
            if next_meta:
                cell_meta[key] = next_meta
            else:
                cell_meta.pop(key, None)
            changed = True

    if not changed and normalized.get("cell_meta") == cell_meta:
        return normalized
    next_document = dict(normalized)
    next_document["cell_meta"] = cell_meta
    return next_document


def _order_registration_rows_by_dynamic_expiration(
    document_json: dict[str, Any],
    *,
    now: date | None = None,
) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if not _is_registration_append_sheet(columns):
        return normalized
    if _get_column_index(columns, NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN) < 0:
        return normalized

    rows: list[list[Any]] = []
    tracking_changed = False
    for row in _extract_document_rows(normalized):
        next_row = _normalize_sheet_row(row, len(columns))
        tracking_changed = _apply_registration_tracking_values_to_row(next_row, columns, now=now) or tracking_changed
        rows.append(next_row)
    ordered_source_indexes = sorted(
        range(len(rows)),
        key=lambda index: _registration_dynamic_group_sort_key(rows[index], columns, index, now=now),
    )
    if ordered_source_indexes == list(range(len(rows))) and not tracking_changed:
        return _apply_registration_archived_row_styles(normalized, now=now)

    row_index_map = {
        source_index: target_index
        for target_index, source_index in enumerate(ordered_source_indexes)
    }
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    next_rows = [
        _remap_row_formula_cell_references(
            rows[source_index],
            columns=columns,
            row_index_map=row_index_map,
            row_index_offset=formula_row_offset,
        )
        for source_index in ordered_source_indexes
    ]
    next_document = _replace_document_data_rows({
        **normalized,
        "columns": columns,
    }, next_rows)
    if isinstance(normalized.get("cell_meta"), dict):
        next_document["cell_meta"] = _remap_cell_meta_rows(
            normalized.get("cell_meta"),
            row_index_map,
            row_offset=_normalize_document_data_start_row(normalized),
        )
    next_document = _remap_document_entity_data_rows(
        next_document,
        normalized,
        row_index_map=row_index_map,
        data_row_count=len(rows),
    )
    return _apply_registration_archived_row_styles(next_document, now=now)


def _get_registration_active_row_count(rows: list[list[Any]], columns: list[str]) -> int:
    if not _is_registration_append_sheet(columns):
        return len(rows)
    return sum(1 for row in rows if not _is_archived_registration_row(row, columns))


def _parse_registration_plain_sequence(value: Any) -> int | None:
    text = _normalize_sheet_text(value)
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return int(float(text))
    return None


def _format_registration_group_sequence(group_number: str, member_number: int, *, width: int = 2) -> str:
    return f"{int(group_number)}_{int(member_number):0{max(width, 2)}d}"


def _registration_import_has_group_sequence_reset(
    import_rows: list[list[Any]],
    columns: list[str],
) -> bool:
    sequence_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    if sequence_index < 0 or group_index < 0:
        return False

    pairs: list[tuple[str, int]] = []
    for row in import_rows:
        group_number = _parse_registration_group_number(row[group_index] if group_index < len(row) else "")
        sequence_number = _parse_registration_plain_sequence(row[sequence_index] if sequence_index < len(row) else "")
        if group_number and sequence_number is not None:
            pairs.append((group_number, sequence_number))

    if len({group for group, _sequence in pairs}) < 2:
        return False

    sequence_groups: dict[int, set[str]] = {}
    for group_number, sequence_number in pairs:
        sequence_groups.setdefault(sequence_number, set()).add(group_number)
    if any(len(groups) > 1 for groups in sequence_groups.values()):
        return True

    previous_group = ""
    previous_sequence: int | None = None
    for group_number, sequence_number in pairs:
        if previous_group and group_number != previous_group and previous_sequence is not None and sequence_number <= previous_sequence:
            return True
        previous_group = group_number
        previous_sequence = sequence_number
    return False


def _should_use_registration_group_scoped_sequences(
    existing_rows: list[list[Any]],
    import_rows: list[list[Any]],
    columns: list[str],
) -> bool:
    sequence_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    return (
        _registration_rows_have_group_scoped_sequences(existing_rows, sequence_index)
        or _registration_rows_have_group_scoped_sequences(import_rows, sequence_index)
        or _registration_import_has_group_sequence_reset(import_rows, columns)
    )


def _normalize_registration_import_sequences(
    existing_rows: list[list[Any]],
    import_rows: list[list[Any]],
    columns: list[str],
    *,
    append_mode: bool,
) -> list[list[Any]]:
    sequence_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    if sequence_index < 0 or not import_rows:
        return import_rows

    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    use_group_scoped = _should_use_registration_group_scoped_sequences(existing_rows, import_rows, columns)
    used_sequences = {
        _normalize_sheet_text(row[sequence_index])
        for row in existing_rows
        if sequence_index < len(row) and _normalize_sheet_text(row[sequence_index])
    }

    next_global_sequence = 1
    group_state: dict[str, tuple[int, int]] = {}
    for row in existing_rows:
        value = row[sequence_index] if sequence_index < len(row) else ""
        grouped = _parse_registration_group_sequence(value)
        if grouped is not None:
            group_number, member_number, width = grouped
            current_member, current_width = group_state.get(group_number, (0, 2))
            group_state[group_number] = (max(current_member, member_number), max(current_width, width))
            continue
        plain = _parse_registration_plain_sequence(value)
        if plain is not None:
            next_global_sequence = max(next_global_sequence, plain + 1)

    def next_group_sequence(group_number: str) -> str:
        current_member, current_width = group_state.get(group_number, (0, 2))
        next_member = current_member + 1
        group_state[group_number] = (next_member, current_width)
        return _format_registration_group_sequence(group_number, next_member, width=current_width)

    normalized_rows: list[list[Any]] = []
    for raw_row in import_rows:
        row = list(raw_row)
        while len(row) <= sequence_index:
            row.append("")

        current_sequence = _normalize_sheet_text(row[sequence_index])
        if use_group_scoped:
            grouped = _parse_registration_group_sequence(current_sequence)
            group_number = (
                _parse_registration_group_number(row[group_index])
                if group_index >= 0 and group_index < len(row)
                else None
            )
            if grouped is not None:
                sequence_group, member_number, width = grouped
                candidate_group = group_number or sequence_group
                candidate = _format_registration_group_sequence(candidate_group, member_number, width=width)
                current_member, current_width = group_state.get(candidate_group, (0, 2))
                group_state[candidate_group] = (max(current_member, member_number), max(current_width, width))
            else:
                plain = _parse_registration_plain_sequence(current_sequence)
                candidate = (
                    _format_registration_group_sequence(group_number, plain, width=2)
                    if group_number and plain is not None
                    else current_sequence
                )
                if group_number and plain is not None:
                    current_member, current_width = group_state.get(group_number, (0, 2))
                    group_state[group_number] = (max(current_member, plain), current_width)

            if append_mode and (not candidate or candidate in used_sequences):
                fallback_group = (
                    group_number
                    or (grouped[0] if grouped is not None else None)
                )
                if fallback_group:
                    candidate = next_group_sequence(fallback_group)
            row[sequence_index] = candidate
            if candidate:
                used_sequences.add(candidate)
        elif append_mode:
            row[sequence_index] = str(next_global_sequence)
            used_sequences.add(row[sequence_index])
            next_global_sequence += 1

        normalized_rows.append(row)
    return normalized_rows


def _coerce_registration_import_rows(
    existing_rows: list[list[Any]],
    import_rows: list[list[Any]],
    columns: list[str],
) -> list[list[Any]]:
    if not import_rows or not _is_registration_append_sheet(columns):
        return import_rows

    sequence_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    order_index = _get_column_index(columns, "微信支付订单号")
    existing_order_ids: set[str] = set()
    if order_index >= 0:
        existing_order_ids = {
            order_id
            for order_id in (_strip_legacy_text_prefix(row[order_index]) for row in existing_rows)
            if order_id and order_id != "/"
        }
    default_group = ""
    if group_index >= 0:
        for row in reversed(existing_rows):
            if _is_archived_registration_row(row, columns):
                continue
            default_group = _normalize_sheet_text(row[group_index])
            if default_group:
                break

    coerced_rows: list[list[Any]] = []
    for row in import_rows:
        if order_index >= 0:
            order_id = _strip_legacy_text_prefix(row[order_index])
            if order_id and order_id != "/":
                if order_id in existing_order_ids:
                    continue
                existing_order_ids.add(order_id)
        next_row = list(row)
        if group_index >= 0 and not _normalize_sheet_text(next_row[group_index]) and default_group:
            next_row[group_index] = default_group
        coerced_rows.append(next_row)
    return _normalize_registration_import_sequences(
        existing_rows,
        coerced_rows,
        columns,
        append_mode=True,
    )


def _filter_duplicate_excel_import_payment_order_rows(
    document_json: dict[str, Any],
    import_rows: list[list[Any]],
    columns: list[str],
) -> tuple[list[list[Any]], int]:
    order_index = _get_column_index(columns, "微信支付订单号")
    if order_index < 0 or not import_rows:
        return import_rows, 0

    existing_order_ids = {
        order_id
        for row in (
            _normalize_sheet_row(raw_row, len(columns))
            for raw_row in _extract_document_rows(_normalize_document_json(document_json))
        )
        if (order_id := _strip_legacy_text_prefix(row[order_index])) and order_id != "/"
    }

    filtered_rows: list[list[Any]] = []
    skipped_count = 0
    for raw_row in import_rows:
        row = _normalize_sheet_row(raw_row, len(columns))
        order_id = _strip_legacy_text_prefix(row[order_index])
        if order_id and order_id != "/":
            if order_id in existing_order_ids:
                skipped_count += 1
                continue
            existing_order_ids.add(order_id)
        filtered_rows.append(row)

    return filtered_rows, skipped_count


def _repair_registration_sequence_column_config(document_json: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    if not _is_registration_append_sheet(_normalize_document_columns(normalized)):
        return document_json
    return _repair_group_scoped_sequence_column_config(normalized, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)


def _insert_document_data_rows_for_excel_import(
    document_json: dict[str, Any],
    insert_index: int,
    import_rows: list[list[Any]],
) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    existing_rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    safe_insert_index = max(0, min(int(insert_index), len(existing_rows)))
    normalized_import_rows = [_normalize_sheet_row(row, len(columns)) for row in import_rows]
    next_rows = [
        *existing_rows[:safe_insert_index],
        *normalized_import_rows,
        *existing_rows[safe_insert_index:],
    ]
    next_document = _replace_document_data_rows(normalized, next_rows)
    if isinstance(normalized.get("cell_meta"), dict) and normalized_import_rows:
        next_document["cell_meta"] = _shift_cell_meta_rows_for_insert(
            normalized.get("cell_meta"),
            safe_insert_index,
            len(normalized_import_rows),
            row_offset=_normalize_document_data_start_row(normalized),
        )
    if safe_insert_index < len(existing_rows):
        next_document = _filter_entity_model_for_document_row_prefix(
            next_document,
            max_document_row=_normalize_document_data_start_row(next_document),
        )
    return next_document


def _append_document_rows_for_excel_import(
    document_json: dict[str, Any],
    import_rows: list[list[Any]],
    *,
    extra_columns: list[str] | None = None,
) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    normalized, _appended_columns = _append_document_extra_columns_for_excel_import(normalized, extra_columns or [])
    columns = _normalize_document_columns(normalized)
    column_count = len(columns)
    existing_rows = [_normalize_sheet_row(row, column_count) for row in _extract_document_rows(normalized)]
    normalized_import_rows = [_normalize_sheet_row(row, column_count) for row in import_rows]
    if _is_registration_append_sheet(columns):
        preserved_row_count = _get_registration_active_row_count(existing_rows, columns)
        coerced_rows = _coerce_registration_import_rows(existing_rows, normalized_import_rows, columns)
        next_document = _replace_document_data_rows(normalized, [*existing_rows, *coerced_rows])
        next_document = _filter_entity_model_for_document_row_prefix(
            next_document,
            max_document_row=_normalize_document_data_start_row(next_document),
        )
        next_document = _order_registration_rows_by_dynamic_expiration(next_document)
        return _repair_registration_sequence_column_config(next_document), preserved_row_count

    return (
        _insert_document_data_rows_for_excel_import(normalized, len(existing_rows), normalized_import_rows),
        len(existing_rows),
    )


def _ensure_registration_linked_user_id_column(document_json: dict[str, Any]) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN in columns:
        return normalized, columns.index(NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN)

    if "参考信息" in columns:
        insert_index = columns.index("参考信息") + 1
    elif "匹配得分" in columns:
        insert_index = columns.index("匹配得分") + 1
    else:
        insert_index = len(columns)
    next_document = _insert_document_column(
        normalized,
        insert_index=insert_index,
        header=NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
        width=220,
    )
    next_document, _style_changed = _apply_registration_standard_user_id_column_styles(next_document)
    next_columns = _normalize_document_columns(next_document)
    return next_document, next_columns.index(NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN)


def _format_registration_detection_candidate_summary(
    candidates: list[NoteSheetRegistrationUserIdDetectionCandidate],
    *,
    limit: int = 3,
) -> str:
    parts: list[str] = []
    for candidate in candidates[:limit]:
        evidence = "、".join(candidate.evidence[:2])
        parts.append(
            f"{candidate.user_id}(视频{candidate.video_count}/打卡{candidate.clockin_count}"
            f"/{candidate.confidence}{('，' + evidence) if evidence else ''})"
        )
    if len(candidates) > limit:
        parts.append(f"另有{len(candidates) - limit}个")
    return "；".join(parts)


def _save_registration_identity_detection(
    *, session: Session, document: SheetDocument, attendance: SheetDocument,
    next_document: dict[str, Any], current_user: User, workbook: WorkbookDocument,
    workbook_id: int | None, source: dict[str, Any] | None, rebuild: bool,
) -> dict[str, Any] | None:
    """Save identity and its projection together regardless of storage owner."""
    course_name = _get_registration_course_name(document, workbook)
    if source is not None:
        from xlsln.kq5034.engine.client import LocalAttendanceSheetClient, AttendanceVersionConflict
        changes = [dict(sheet_id=_require_sheet_numeric_id(document),
                        expected_version=source["version"], document_json=next_document)]
        att_id = _require_sheet_numeric_id(attendance)
        if rebuild:
            att_source = _bind_independent_attendance_document(attendance, sheet_id=att_id, workbook_id=workbook_id)
            if att_source is None:
                raise HTTPException(status_code=409, detail="考勤表不属于相同运行时")
            projected, _ = _sync_registration_rows_to_attendance_document(next_document, att_source["document_json"])
            changes.append(dict(sheet_id=att_id, expected_version=att_source["version"], document_json=projected))
        try:
            results = LocalAttendanceSheetClient().replace_documents(
                changes, rebuild_attendance_sheet_id=att_id if rebuild else None, course_name=course_name,
            )
        except AttendanceVersionConflict as exc:
            raise HTTPException(status_code=409, detail="工作表数据已更新，请刷新后重试") from exc
        _bind_independent_attendance_document(document, sheet_id=_require_sheet_numeric_id(document), workbook_id=workbook_id)
        _broadcast_sheet_resource_update(document)
        if rebuild:
            _bind_independent_attendance_document(attendance, sheet_id=att_id, workbook_id=workbook_id)
            _broadcast_sheet_resource_update(attendance)
        return results[-1].get("rebuild")
    changed = next_document != dict(document.document_json or {})
    if changed:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id
        document.updated_at = time.time()
        session.add(document)
    summary = None
    if rebuild:
        summary = _rebuild_registration_attendance_after_user_id_detection(
            session, attendance=attendance, course_name=course_name,
        )
        attendance.updated_by_user_id = current_user.id
        attendance.updated_at = time.time()
        session.add(attendance)
    session.commit()
    session.refresh(document)
    if changed:
        _broadcast_sheet_resource_update(document)
    if rebuild:
        session.refresh(attendance)
    return summary


def _rebuild_registration_attendance_after_user_id_detection(
    session: Session,
    *,
    attendance: SheetDocument,
    course_name: str,
) -> dict[str, Any]:
    attendance_sheet_id = int(attendance.numeric_id or attendance.id)
    course_text = _normalize_sheet_text(course_name)
    if "梵呗" in course_text:
        from backend.core.attendance.fanbei_course_sheets import rebuild_fanbei_attendance_from_course_sheets

        return rebuild_fanbei_attendance_from_course_sheets(
            session,
            attendance_sheet_id=attendance_sheet_id,
        )

    from backend.core.attendance.nianzhu_course_sheets import rebuild_nianzhu_attendance_from_course_sheets

    return rebuild_nianzhu_attendance_from_course_sheets(
        session,
        attendance_sheet_id=attendance_sheet_id,
        active_only=True,
        course_name=course_name,
    )


def _build_attendance_video_refund_formula(
    document_json: dict[str, Any],
    columns: list[str],
    *,
    row_number: int,
) -> str | None:
    ranges = _formula_row_ranges(_attendance_video_progress_column_indexes(columns), row_number)
    if not ranges:
        return None
    rules = {
        key: amount
        for key, amount in _attendance_video_refund_rules(document_json).items()
        if key and amount > 0
    }
    if not rules:
        return None
    parts: list[str] = []
    for key, amount in rules.items():
        amount_text = _format_registration_match_cell(amount)
        parts.extend(f'COUNTIF({range_ref},"*{key}*")*{amount_text}' for range_ref in ranges)
    return "=" + "+".join(parts)


def _attendance_video_refund_rules(document_json: dict[str, Any]) -> dict[str, int]:
    def normalize_rules(raw_rules: Any) -> dict[str, int]:
        if not isinstance(raw_rules, dict):
            return {}
        rules: dict[str, int] = {}
        for key, value in raw_rules.items():
            text_key = _normalize_sheet_text(key)
            if not text_key:
                continue
            try:
                amount = int(float(value))
            except (TypeError, ValueError):
                continue
            rules[text_key] = amount
        return rules

    source_meta = document_json.get("source_meta") if isinstance(document_json.get("source_meta"), dict) else {}
    raw_rules = source_meta.get("timed_video_rules") if isinstance(source_meta, dict) else None
    rules = normalize_rules(raw_rules)
    if rules:
        return rules

    columns = _normalize_document_columns(document_json)
    video_refund_index = _get_column_index(columns, "视频应返款")
    if video_refund_index < 0:
        return {}

    grid_rows = _extract_document_grid_rows(document_json)
    data_start_row = _normalize_document_data_start_row(document_json)
    candidates: list[Any] = []
    if grid_rows:
        merged_cells = _normalize_sheet_merged_cells(
            document_json.get("merged_cells"),
            row_count=len(grid_rows),
            column_count=len(columns),
        )
        for row_index, row in enumerate(grid_rows[:data_start_row]):
            source_row_index = row_index
            source_column_index = video_refund_index
            for merged_cell in merged_cells:
                if (
                    int(merged_cell["row"]) <= row_index < int(merged_cell["row"]) + int(merged_cell["rowspan"])
                    and int(merged_cell["col"]) <= video_refund_index < int(merged_cell["col"]) + int(merged_cell["colspan"])
                ):
                    source_row_index = int(merged_cell["row"])
                    source_column_index = int(merged_cell["col"])
                    break
            source_row = grid_rows[source_row_index]
            if source_column_index < len(source_row):
                candidates.append(source_row[source_column_index])

    for row in _extract_document_rows(document_json):
        if video_refund_index < len(row):
            candidates.append(row[video_refund_index])

    for candidate in candidates:
        parsed_rules = parse_compact_refund_rules(candidate)
        if parsed_rules:
            return parsed_rules

        text = _normalize_sheet_text(candidate)
        formula_rules: dict[str, int] = {}
        for key, amount in re.findall(r'"\*([^"*]+)\*"\)\s*\*\s*(\d+(?:\.\d+)?)', text):
            text_key = _normalize_sheet_text(key)
            if not text_key:
                continue
            formula_rules[text_key] = int(float(amount))
        if formula_rules:
            formula_rules.setdefault("回放", 0)
            return formula_rules

    return {}


def _default_registration_match_browser_fallback(action: str) -> bool:
    if action in {
        NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
        NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
    }:
        return True
    return bool(NOTE_SHEET_REGISTRATION_USER_BROWSER_FALLBACK_DEFAULT)


def _serialize_registration_match_run(
    run: dict[str, Any] | None,
    *,
    sheet: NoteSheetDetailResponse | None = None,
    already_running: bool = False,
    sheet_id: int | None = None,
    action: str | None = None,
    workbook_id: int | None = None,
) -> NoteSheetRegistrationMatchRunResponse:
    if run is None:
        return NoteSheetRegistrationMatchRunResponse(
            sheet_id=int(sheet_id or 0),
            workbook_id=workbook_id,
            action=str(action or ""),
            sheet=sheet,
        )
    return NoteSheetRegistrationMatchRunResponse(
        run_id=str(run.get("run_id") or ""),
        action=str(run.get("action") or ""),
        sheet_id=int(run.get("sheet_id") or 0),
        workbook_id=run.get("workbook_id"),
        status=run.get("status") or "idle",
        phase=str(run.get("phase") or ""),
        use_browser_fallback=bool(run.get("use_browser_fallback")),
        already_running=already_running,
        cancel_requested=bool(run.get("cancel_requested")),
        queued_at=run.get("queued_at"),
        started_at=run.get("started_at"),
        finished_at=run.get("finished_at"),
        total_count=int(run.get("total_count") or 0),
        processed_count=int(run.get("processed_count") or 0),
        updated_count=int(run.get("updated_count") or 0),
        skipped_count=int(run.get("skipped_count") or 0),
        error_count=int(run.get("error_count") or 0),
        warning_count=int(run.get("warning_count") or 0),
        message=str(run.get("message") or ""),
        error_message=run.get("error_message"),
        sheet=sheet,
    )


def _start_registration_match_run(
    *,
    sheet_id: int,
    workbook_id: int | None,
    action: str,
    current_user: User,
    use_browser_fallback: bool,
    force_restart: bool,
) -> NoteSheetRegistrationMatchRunResponse:
    if action not in NOTE_SHEET_REGISTRATION_BACKGROUND_ACTIONS:
        raise HTTPException(status_code=400, detail="该动作暂未接入后台任务")
    with _REGISTRATION_MATCH_RUN_LOCK:
        conflicting_runs = _get_conflicting_registration_match_runs(sheet_id)
        if conflicting_runs:
            if not force_restart:
                return _serialize_registration_match_run(dict(conflicting_runs[0]), already_running=True)
            for active_run in conflicting_runs:
                _request_cancel_registration_match_run(str(active_run.get("run_id") or ""))

        run_id = uuid.uuid4().hex
        run = {
            "run_id": run_id,
            "action": action,
            "sheet_id": int(sheet_id),
            "workbook_id": workbook_id,
            "status": "pending",
            "phase": "",
            "use_browser_fallback": bool(use_browser_fallback),
            "current_user_id": current_user.id,
            "cancel_requested": False,
            "queued_at": time.time(),
            "started_at": None,
            "finished_at": None,
            "total_count": 0,
            "processed_count": 0,
            "updated_count": 0,
            "skipped_count": 0,
            "error_count": 0,
            "warning_count": 0,
            "message": "任务已排队",
            "error_message": None,
        }
        _REGISTRATION_MATCH_RUNS[run_id] = run
        _REGISTRATION_MATCH_ACTIVE_BY_KEY[_registration_match_run_key(sheet_id, action)] = run_id
        _write_note_sheet_run_state("registration-match", run)

    try:
        local_run = submit_local_job(
            job_type="attendance.registration-match",
            user_id=current_user.id,
            resource_key=f"resource:note-sheet:{sheet_id}",
            payload={
                "run_id": run_id,
                "action": action,
                "sheet_id": sheet_id,
                "workbook_id": workbook_id,
                "current_user_snapshot": {
                    "id": current_user.id,
                    "username": current_user.username,
                    "is_superuser": current_user.is_superuser,
                },
                "use_browser_fallback": use_browser_fallback,
            },
        )
        _update_registration_match_run(run_id, local_job_id=local_run.id)
    except Exception as exc:
        _finish_registration_match_run(
            run_id,
            "failed",
            message="无法启动综合更新任务",
            error_message=str(exc),
        )
        raise HTTPException(status_code=503, detail="无法启动考勤表本地任务") from exc
    return _serialize_registration_match_run(_get_registration_match_run_snapshot(run_id))


def _serialize_clockin_link_detection_run(
    run: dict[str, Any] | None,
    *,
    sheet: NoteSheetDetailResponse | None = None,
    already_running: bool = False,
    sheet_id: int | None = None,
    workbook_id: int | None = None,
) -> NoteSheetClockinLinkDetectionRunResponse:
    if run is None:
        return NoteSheetClockinLinkDetectionRunResponse(
            sheet_id=int(sheet_id or 0),
            workbook_id=workbook_id,
            sheet=sheet,
        )
    return NoteSheetClockinLinkDetectionRunResponse(
        run_id=str(run.get("run_id") or ""),
        action=NOTE_SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT,
        sheet_id=int(run.get("sheet_id") or 0),
        workbook_id=run.get("workbook_id"),
        status=run.get("status") or "idle",
        phase=str(run.get("phase") or ""),
        already_running=already_running,
        cancel_requested=bool(run.get("cancel_requested")),
        queued_at=run.get("queued_at"),
        started_at=run.get("started_at"),
        finished_at=run.get("finished_at"),
        total_count=int(run.get("total_count") or 0),
        processed_count=int(run.get("processed_count") or 0),
        updated_count=int(run.get("updated_count") or 0),
        skipped_count=int(run.get("skipped_count") or 0),
        error_count=int(run.get("error_count") or 0),
        warning_count=int(run.get("warning_count") or 0),
        message=str(run.get("message") or ""),
        error_message=run.get("error_message"),
        provider_id=str(run.get("provider_id") or NOTE_SHEET_CLOCKIN_LINK_DETECTION_PROVIDER_ID),
        model=str(run.get("model") or NOTE_SHEET_CLOCKIN_LINK_DETECTION_MODEL),
        results=list(run.get("results") or []),
        warnings=list(run.get("warnings") or []),
        sheet=sheet,
    )


def _start_clockin_link_detection_run(
    *,
    sheet_id: int,
    workbook_id: int | None,
    current_user: User,
    provider_id: str,
    model: str,
    force_restart: bool,
) -> NoteSheetClockinLinkDetectionRunResponse:
    active_run = _get_active_clockin_link_detection_run_snapshot(sheet_id)
    if active_run:
        if not force_restart:
            return _serialize_clockin_link_detection_run(active_run, already_running=True)
        _request_cancel_clockin_link_detection_run(str(active_run.get("run_id") or ""))

    run_id = uuid.uuid4().hex
    run = {
        "run_id": run_id,
        "action": NOTE_SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT,
        "sheet_id": int(sheet_id),
        "workbook_id": workbook_id,
        "status": "pending",
        "phase": "",
        "current_user_id": current_user.id,
        "cancel_requested": False,
        "queued_at": time.time(),
        "started_at": None,
        "finished_at": None,
        "total_count": 0,
        "processed_count": 0,
        "updated_count": 0,
        "skipped_count": 0,
        "error_count": 0,
        "warning_count": 0,
        "message": "任务已排队",
        "error_message": None,
        "provider_id": provider_id,
        "model": model,
        "results": [],
        "warnings": [],
    }
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        _CLOCKIN_LINK_DETECTION_RUNS[run_id] = run
        _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET[int(sheet_id)] = run_id
        _write_note_sheet_run_state("clockin-link-detection", run)

    try:
        local_run = submit_local_job(
            job_type="attendance.clockin-link-detection",
            user_id=current_user.id,
            resource_key=f"resource:note-sheet:{sheet_id}",
            payload={
                "run_id": run_id,
                "sheet_id": sheet_id,
                "workbook_id": workbook_id,
                "current_user_snapshot": {
                    "id": current_user.id,
                    "username": current_user.username,
                    "is_superuser": current_user.is_superuser,
                },
                "provider_id": provider_id,
                "model": model,
            },
        )
        _update_clockin_link_detection_run(run_id, local_job_id=local_run.id)
    except Exception as exc:
        _finish_clockin_link_detection_run(
            run_id,
            "failed",
            message="无法启动打卡链接检测",
            error_message=str(exc),
        )
        raise HTTPException(status_code=503, detail="无法启动考勤表本地任务") from exc
    return _serialize_clockin_link_detection_run(_get_clockin_link_detection_run_snapshot(run_id))


def _extract_excel_workbook_payload(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    if len(raw_bytes) > NOTE_SHEET_EXCEL_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Excel 文件过大，当前导入上限为 12MB")

    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="服务端缺少 openpyxl，无法解析 Excel") from exc

    try:
        from backend.core.resources.excel_import import load_import_workbook
        workbook = load_import_workbook(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Excel 文件无法读取：{exc}") from exc

    source_sheet_count = len(workbook.sheetnames)
    sheets: list[dict[str, Any]] = []
    total_nonempty_rows = 0
    try:
        for worksheet in workbook.worksheets[:NOTE_SHEET_EXCEL_IMPORT_MAX_SHEETS]:
            max_row = min(int(worksheet.max_row or 0), NOTE_SHEET_EXCEL_IMPORT_MAX_ROWS_PER_SHEET)
            max_col = min(int(worksheet.max_column or 0), NOTE_SHEET_EXCEL_IMPORT_MAX_COLS_PER_SHEET)
            sheet_rows: list[dict[str, Any]] = []
            if max_row <= 0 or max_col <= 0:
                sheets.append({
                    "name": worksheet.title,
                    "max_row": int(worksheet.max_row or 0),
                    "max_column": int(worksheet.max_column or 0),
                    "rows": sheet_rows,
                })
                continue

            for row_number, row in enumerate(worksheet.iter_rows(max_row=max_row, max_col=max_col), start=1):
                values = [_normalize_excel_import_cell(cell.value) for cell in row]
                while values and not values[-1]:
                    values.pop()
                if not any(values):
                    continue
                total_nonempty_rows += 1
                if total_nonempty_rows > NOTE_SHEET_EXCEL_IMPORT_MAX_NONEMPTY_ROWS:
                    raise HTTPException(status_code=413, detail="Excel 非空行过多，当前首版导入上限为 900 行")
                sheet_rows.append({
                    "row_number": row_number,
                    "values": values,
                })

            sheets.append({
                "name": worksheet.title,
                "max_row": int(worksheet.max_row or 0),
                "max_column": int(worksheet.max_column or 0),
                "scanned_row_count": max_row,
                "scanned_column_count": max_col,
                "rows": sheet_rows,
            })
    finally:
        workbook.close()

    if not any(sheet.get("rows") for sheet in sheets):
        raise HTTPException(status_code=400, detail="Excel 中没有可读取的非空行")

    return {
        "file_name": filename,
        "sheet_count": source_sheet_count,
        "sheets": sheets,
    }


def _get_excel_import_column_notes(document_json: dict[str, Any], columns: list[str]) -> dict[str, str]:
    column_configs = document_json.get("column_configs")
    if not isinstance(column_configs, dict):
        return {}
    notes: dict[str, str] = {}
    for header in columns:
        config = column_configs.get(header)
        if isinstance(config, dict):
            note = _normalize_sheet_text(config.get("note"))
            if note:
                notes[header] = note
    return notes


def _build_note_sheet_excel_import_prompt(
    *,
    document_json: dict[str, Any],
    workbook_payload: dict[str, Any],
    instruction: str,
    action_document_row: int | None = None,
    action_column: int | None = None,
    mode: Literal["append", "reset", "sync"] = "reset",
) -> str:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    data_start_row = _normalize_document_data_start_row(normalized)
    grid_rows = _extract_document_grid_rows(normalized)
    preserved_rows = _get_excel_import_preserved_data_rows(
        normalized,
        action_document_row=action_document_row,
        action_column=action_column,
    )
    target_context = {
        "columns": columns,
        "column_notes": _get_excel_import_column_notes(normalized, columns),
        "header_rows": grid_rows[:data_start_row],
        "preserved_leading_data_rows": preserved_rows,
        "imported_rows_should_start_after_preserved_count": len(preserved_rows),
        "import_mode": mode,
        "trigger_action": {
            "type": NOTE_SHEET_CELL_ACTION_EXCEL_IMPORT_RESET,
            "document_row": action_document_row,
            "column": action_column,
        },
    }
    user_instruction = instruction.strip() or "无补充说明。"
    return "\n\n".join([
        "请把 Excel 工作簿标准化为目标 sheet 的数据行。",
        "注意：Excel 文件名只作为来源信息，可能不准确；课程、日期和字段判断必须以用户补充说明、目标 sheet 结构、工作表表头和数据内容为准。",
        "目标 sheet 结构：",
        json.dumps(target_context, ensure_ascii=False, indent=2),
        "用户补充说明：",
        user_instruction,
        "Excel 工作簿抽取结果：",
        json.dumps(workbook_payload, ensure_ascii=False, indent=2),
    ])


def _parse_note_sheet_excel_import_json(content: str) -> dict[str, Any]:
    text = content.strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise HTTPException(status_code=502, detail="DeepSeek 未返回 JSON 对象")
        try:
            payload = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail=f"DeepSeek 返回的 JSON 无法解析：{exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="DeepSeek 返回 JSON 必须是对象")
    return payload


def _extract_note_sheet_excel_import_extra_columns(
    payload: dict[str, Any],
    columns: list[str],
    raw_rows: list[Any],
) -> list[str]:
    extra_headers: list[str] = []
    used_keys = {_normalize_import_record_key(column) for column in columns}

    raw_extra_columns = payload.get("extra_columns")
    if isinstance(raw_extra_columns, list):
        for raw_header in raw_extra_columns:
            if isinstance(raw_header, dict):
                raw_header = (
                    raw_header.get("header")
                    or raw_header.get("name")
                    or raw_header.get("label")
                    or raw_header.get("field")
                )
            _append_excel_import_extra_column_header(extra_headers, used_keys, raw_header)

    target_keys = {_normalize_import_record_key(column) for column in columns}
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            continue
        for raw_key, raw_value in raw_row.items():
            key = _normalize_import_record_key(raw_key)
            if key in target_keys or not _normalize_sheet_text(raw_value):
                continue
            _append_excel_import_extra_column_header(extra_headers, used_keys, raw_key)

    return extra_headers


def _coerce_note_sheet_excel_import_rows(payload: dict[str, Any], columns: list[str]) -> tuple[list[list[Any]], list[str]]:
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise HTTPException(status_code=502, detail="DeepSeek 返回 JSON 缺少 rows 数组")

    extra_columns = _extract_note_sheet_excel_import_extra_columns(payload, columns, raw_rows)
    output_columns = [*columns, *extra_columns]
    normalized_rows: list[list[Any]] = []
    for raw_row in raw_rows:
        if isinstance(raw_row, dict):
            exact_row = {_normalize_sheet_text(key): value for key, value in raw_row.items()}
            normalized_key_row = {_normalize_import_record_key(key): value for key, value in raw_row.items()}
            row = [
                _normalize_excel_import_cell_for_column(
                    column,
                    exact_row.get(column, normalized_key_row.get(_normalize_import_record_key(column), "")),
                )
                for column in output_columns
            ]
        elif isinstance(raw_row, list):
            row = [
                _normalize_excel_import_cell_for_column(column, value)
                for column, value in zip(output_columns, _normalize_sheet_row(raw_row, len(output_columns)))
            ]
        else:
            continue
        row = _normalize_registration_overseas_cells(row, output_columns)
        if any(_normalize_sheet_text(cell) for cell in row):
            normalized_rows.append(row)

    if not normalized_rows:
        raise HTTPException(status_code=422, detail="DeepSeek 没有识别到可导入的数据行")
    return normalized_rows, extra_columns


def _normalize_excel_import_header_key(value: Any) -> str:
    header = _normalize_excel_import_extra_column_header(value)
    header = re.sub(r"（\s*(?:必填|自动)\s*）|\(\s*(?:必填|自动)\s*\)", "", header)
    return _normalize_import_record_key(header)


def _is_registration_overseas_marker(value: Any) -> bool:
    text = _normalize_sheet_text(value).strip().lower()
    if not text:
        return False
    normalized = re.sub(r"[\s,，;；、/]+", "", text)
    return normalized in {
        "海外",
        "国外",
        "国际",
        "国际学员",
        "国际学生",
        "时差",
        "海外学员",
        "海外学生",
        "国外学员",
        "国外学生",
        "yes",
        "true",
        "1",
        "是",
    }


def _normalize_registration_overseas_cells(row: list[Any], columns: list[str]) -> list[Any]:
    if not _is_registration_append_sheet(columns):
        return row
    remark_index = _get_column_index(columns, "备注")
    overseas_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN)
    if remark_index < 0 or overseas_index < 0:
        return row
    next_row = _normalize_sheet_row(row, len(columns))
    if _is_registration_overseas_marker(next_row[remark_index]):
        next_row[overseas_index] = "是"
        next_row[remark_index] = ""
    return next_row


REGISTRATION_GROUP_SEQUENCE_SOURCE_ALIASES: dict[str, tuple[str, ...]] = {
    "group": ("分组", "组别", "组号"),
    "sequence": ("序号", "编号", "学号"),
    "remark": ("备注", "说明"),
    "overseas": (NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN, "国外", "国际学员", "国际学生", "时差"),
    "submitted_at": ("提交时间", "提交日期", "报名时间"),
    "name": ("姓名", "真实姓名", "真实姓名（必填）", "提交者", "提交者（自动）"),
    "nickname": ("微信昵称", "昵称", "微信名"),
    "phone": ("手机号", "手机", "手机号码", "联系电话"),
    "payment_order": ("微信支付订单号", "交易单号", "支付订单号"),
    "merchant_order": ("商户订单号", "商户单号", "订单号"),
    "amount": ("订单金额", "支付金额", "金额", "订单金额 "),
}
REGISTRATION_GROUP_SEQUENCE_SOURCE_KEYS = {
    field: {_normalize_excel_import_header_key(alias) for alias in aliases}
    for field, aliases in REGISTRATION_GROUP_SEQUENCE_SOURCE_ALIASES.items()
}


def _registration_source_header_field(value: Any) -> str | None:
    key = _normalize_excel_import_header_key(value)
    if not key:
        return None
    for field, keys in REGISTRATION_GROUP_SEQUENCE_SOURCE_KEYS.items():
        if key in keys:
            return field
    return None


def _registration_group_sequence_row_keys(row: dict[str, str]) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    phone = _strip_legacy_text_prefix(row.get("phone"))
    merchant_order = _strip_legacy_text_prefix(row.get("merchant_order"))
    payment_order = _strip_legacy_text_prefix(row.get("payment_order"))
    name = _normalize_sheet_text(row.get("name"))
    nickname = _normalize_sheet_text(row.get("nickname"))
    if phone:
        keys.append(("phone", phone))
    if merchant_order:
        keys.append(("merchant_order", merchant_order))
        keys.append(("order", merchant_order))
    if payment_order:
        keys.append(("payment_order", payment_order))
        keys.append(("order", payment_order))
    if name and nickname:
        keys.append(("name_nickname", f"{name}\n{nickname}"))
    if name:
        keys.append(("name", name))
    return keys


def _normalize_registration_source_order_fields(row: dict[str, str]) -> dict[str, str]:
    next_row = dict(row)
    payment_order = _strip_legacy_text_prefix(next_row.get("payment_order"))
    merchant_order = _strip_legacy_text_prefix(next_row.get("merchant_order"))
    if payment_order and not merchant_order and re.match(r"^MA\d{8,}", payment_order, re.I):
        next_row["merchant_order"] = payment_order
        next_row["payment_order"] = ""
    elif merchant_order and not payment_order and re.match(r"^42\d{16,}", merchant_order):
        next_row["payment_order"] = merchant_order
        next_row["merchant_order"] = ""
    return next_row


def _extract_registration_group_sequence_source_rows(workbook_payload: dict[str, Any]) -> list[dict[str, str]]:
    source_rows: list[dict[str, str]] = []
    sheets = workbook_payload.get("sheets")
    if not isinstance(sheets, list):
        return source_rows

    for sheet in sheets:
        sheet_rows = sheet.get("rows") if isinstance(sheet, dict) else None
        if not isinstance(sheet_rows, list) or not sheet_rows:
            continue

        best_header_index = -1
        best_fields: dict[int, str] = {}
        best_score = 0
        for index, raw_row in enumerate(sheet_rows[:12]):
            values = raw_row.get("values") if isinstance(raw_row, dict) else None
            if not isinstance(values, list):
                continue
            fields = {
                column_index: field
                for column_index, value in enumerate(values)
                if (field := _registration_source_header_field(value))
            }
            score = len(set(fields.values()))
            if "sequence" in fields.values():
                score += 3
            if {"phone", "merchant_order", "payment_order"} & set(fields.values()):
                score += 2
            if score > best_score:
                best_header_index = index
                best_fields = fields
                best_score = score

        if best_header_index < 0 or "sequence" not in best_fields.values() or best_score < 4:
            continue

        current_group = ""
        for raw_row in sheet_rows[best_header_index + 1:]:
            values = raw_row.get("values") if isinstance(raw_row, dict) else None
            if not isinstance(values, list):
                continue
            row = {
                field: _normalize_excel_import_cell(values[column_index] if column_index < len(values) else "")
                for column_index, field in best_fields.items()
            }
            row = _normalize_registration_source_order_fields(row)
            if _is_registration_overseas_marker(row.get("remark")) and not _normalize_sheet_text(row.get("overseas")):
                row["overseas"] = "是"
                row["remark"] = ""
            visible_values = [_normalize_sheet_text(value) for value in row.values()]
            if not any(visible_values):
                continue
            if any(
                _normalize_excel_import_header_key(value) in REGISTRATION_GROUP_SEQUENCE_SOURCE_KEYS["sequence"]
                for value in visible_values
            ):
                continue

            row_group_text = _normalize_sheet_text(row.get("group"))
            if _parse_registration_group_number(row_group_text):
                current_group = row_group_text

            grouped = _parse_registration_group_sequence(row.get("sequence"))
            if grouped is None:
                continue

            group_number, member_number, width = grouped
            row["sequence"] = _format_registration_group_sequence(group_number, member_number, width=width)
            row_group_number = _parse_registration_group_number(row_group_text)
            current_group_number = _parse_registration_group_number(current_group)
            if row_group_number and row_group_number != group_number:
                row["group"] = f"{group_number}组"
            elif not row_group_number and current_group_number and current_group_number != group_number:
                row["group"] = f"{group_number}组"
            elif not row_group_number:
                row["group"] = current_group or f"{group_number}组"
            if _registration_group_sequence_row_keys(row):
                source_rows.append(row)

    return source_rows


def _build_unique_registration_group_sequence_lookup(
    source_rows: list[dict[str, str]],
) -> dict[tuple[str, str], dict[str, str]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in source_rows:
        for key in _registration_group_sequence_row_keys(row):
            grouped.setdefault(key, []).append(row)

    lookup: dict[tuple[str, str], dict[str, str]] = {}
    for key, rows in grouped.items():
        sequence_values = {_normalize_sheet_text(row.get("sequence")) for row in rows}
        if len(sequence_values) == 1:
            lookup[key] = rows[0]
    return lookup


def _prefer_registration_group_sequences_from_workbook(
    *,
    workbook_payload: dict[str, Any],
    rows: list[list[Any]],
    columns: list[str],
) -> tuple[list[list[Any]], int, int]:
    if not rows or not _is_registration_append_sheet(columns):
        return rows, 0, 0

    sequence_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    if sequence_index < 0:
        return rows, 0, 0

    source_rows = _extract_registration_group_sequence_source_rows(workbook_payload)
    if not source_rows:
        return rows, 0, 0
    lookup = _build_unique_registration_group_sequence_lookup(source_rows)
    if not lookup:
        return rows, 0, 0

    field_indexes = {
        "phone": _get_column_index(columns, "手机号"),
        "merchant_order": _get_column_index(columns, "商户订单号"),
        "payment_order": _get_column_index(columns, "微信支付订单号"),
        "amount": _get_column_index(columns, "订单金额"),
        "submitted_at": _get_column_index(columns, "提交时间"),
        "remark": _get_column_index(columns, "备注"),
        "overseas": _get_column_index(columns, NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN),
        "name": _get_column_index(columns, "姓名"),
        "nickname": _get_column_index(columns, "微信昵称"),
    }

    def cell(row: list[Any], field: str) -> str:
        index = field_indexes.get(field, -1)
        return _normalize_sheet_text(row[index]) if index >= 0 and index < len(row) else ""

    changed_count = 0
    source_field_count = 0
    next_rows: list[list[Any]] = []
    for raw_row in rows:
        row = _normalize_sheet_row(raw_row, len(columns))
        candidate = {
            "phone": _strip_legacy_text_prefix(cell(row, "phone")),
            "merchant_order": _strip_legacy_text_prefix(cell(row, "merchant_order")),
            "payment_order": _strip_legacy_text_prefix(cell(row, "payment_order")),
            "name": cell(row, "name"),
            "nickname": cell(row, "nickname"),
        }
        matched_source: dict[str, str] | None = None
        for key in _registration_group_sequence_row_keys(candidate):
            matched_source = lookup.get(key)
            if matched_source is not None:
                break
        if matched_source is None:
            next_rows.append(row)
            continue

        next_sequence = _normalize_sheet_text(matched_source.get("sequence"))
        if next_sequence and _normalize_sheet_text(row[sequence_index]) != next_sequence:
            row[sequence_index] = next_sequence
            changed_count += 1
        if group_index >= 0 and not _normalize_sheet_text(row[group_index]):
            group_value = _normalize_sheet_text(matched_source.get("group"))
            if group_value:
                row[group_index] = group_value

        source_field_changed = False
        for field, target_column in (
            ("submitted_at", "提交时间"),
            ("remark", "备注"),
            ("overseas", NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN),
            ("amount", "订单金额"),
        ):
            index = field_indexes.get(field, -1)
            value = _normalize_sheet_text(matched_source.get(field))
            if index >= 0 and value and _normalize_sheet_text(row[index]) != value:
                row[index] = value
                source_field_changed = True

        merchant_index = field_indexes.get("merchant_order", -1)
        payment_index = field_indexes.get("payment_order", -1)
        source_merchant_order = _strip_legacy_text_prefix(matched_source.get("merchant_order"))
        source_payment_order = _strip_legacy_text_prefix(matched_source.get("payment_order"))
        if merchant_index >= 0 and source_merchant_order:
            if _strip_legacy_text_prefix(row[merchant_index]) != source_merchant_order:
                row[merchant_index] = source_merchant_order
                source_field_changed = True
            if (
                payment_index >= 0
                and not source_payment_order
                and (
                    _strip_legacy_text_prefix(row[payment_index]) == source_merchant_order
                    or re.match(r"^MA\d{8,}", _strip_legacy_text_prefix(row[payment_index]), re.I)
                )
            ):
                row[payment_index] = ""
                source_field_changed = True
        if (
            payment_index >= 0
            and source_payment_order
            and _strip_legacy_text_prefix(row[payment_index]) != source_payment_order
        ):
            row[payment_index] = source_payment_order
            source_field_changed = True
        if source_field_changed:
            source_field_count += 1
        row = _normalize_registration_overseas_cells(row, columns)
        next_rows.append(row)

    return next_rows, changed_count, source_field_count


def _sync_registration_import_rows_with_existing(
    current_document: dict[str, Any],
    import_rows: list[list[Any]],
    columns: list[str],
) -> tuple[list[list[Any]], int, int, int]:
    """Use the uploaded roster as membership authority while preserving known fields.

    The source rows decide who remains and provide any non-empty changed values. A
    uniquely matched existing row supplies only fields that the source left blank.
    """

    if not import_rows or not _is_registration_append_sheet(columns):
        return import_rows, 0, len(_extract_document_rows(current_document)), 0

    current_rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(current_document)
    ]
    field_indexes = {
        "phone": _get_column_index(columns, "手机号"),
        "merchant_order": _get_column_index(columns, "商户订单号"),
        "payment_order": _get_column_index(columns, "微信支付订单号"),
        "name": _get_column_index(columns, "姓名"),
        "nickname": _get_column_index(columns, "微信昵称"),
    }

    def candidate(row: list[Any]) -> dict[str, str]:
        return {
            field: _normalize_sheet_text(row[index]) if 0 <= index < len(row) else ""
            for field, index in field_indexes.items()
        }

    grouped_indexes: dict[tuple[str, str], list[int]] = {}
    for index, row in enumerate(current_rows):
        for key in _registration_group_sequence_row_keys(candidate(row)):
            grouped_indexes.setdefault(key, []).append(index)
    unique_lookup = {
        key: indexes[0]
        for key, indexes in grouped_indexes.items()
        if len(set(indexes)) == 1
    }

    matched_indexes: set[int] = set()
    preserved_cell_count = 0
    merged_rows: list[list[Any]] = []
    for raw_row in import_rows:
        row = _normalize_sheet_row(raw_row, len(columns))
        matched_candidates = {
            unique_lookup[key]
            for key in _registration_group_sequence_row_keys(candidate(row))
            if key in unique_lookup
        }
        if len(matched_candidates) == 1:
            matched_index = next(iter(matched_candidates))
            existing_row = current_rows[matched_index]
            matched_indexes.add(matched_index)
            for column_index, current_value in enumerate(existing_row):
                if not _normalize_sheet_text(row[column_index]) and _normalize_sheet_text(current_value):
                    row[column_index] = current_value
                    preserved_cell_count += 1
        merged_rows.append(row)

    return (
        merged_rows,
        len(matched_indexes),
        max(0, len(current_rows) - len(matched_indexes)),
        preserved_cell_count,
    )


def _normalize_import_message_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_normalize_sheet_text(item) for item in value if _normalize_sheet_text(item)]


def _run_note_sheet_excel_import_deepseek(
    *,
    document_json: dict[str, Any],
    workbook_payload: dict[str, Any],
    instruction: str,
    session: Session,
    current_user: User,
    action_document_row: int | None = None,
    action_column: int | None = None,
    mode: Literal["append", "reset", "sync"] = "reset",
) -> tuple[list[list[Any]], list[str], list[str], list[str]]:
    columns = _normalize_document_columns(document_json)
    prompt = _build_note_sheet_excel_import_prompt(
        document_json=document_json,
        workbook_payload=workbook_payload,
        instruction=instruction,
        action_document_row=action_document_row,
        action_column=action_column,
        mode=mode,
    )
    runtime = resolve_ai_app_runtime_config(
        session=session,
        current_user=current_user,
        app_id=AI_APP_NOTE_SHEET_EXCEL_IMPORT,
    )
    attempts = max(1, int(os.environ.get("CODEYUN_NOTE_SHEET_EXCEL_IMPORT_MAX_ATTEMPTS") or NOTE_SHEET_EXCEL_IMPORT_MAX_ATTEMPTS))
    provider_id = str(runtime.get("provider") or NOTE_SHEET_EXCEL_IMPORT_PROVIDER_ID)
    model = ''  # Inherit local Claude Code, not historical per-app model pins.
    last_error_status = 502
    last_error_detail = ""
    last_error_attempt = 0

    for attempt in range(1, attempts + 1):
        retry_suffix = ""
        if attempt > 1 and last_error_detail:
            retry_suffix = "\n\n上一次 AI 导入失败，请严格返回合法 JSON 对象，并确保 rows 是可导入的数据行。上一次错误：" + last_error_detail
        try:
            response = chat_with_provider(
                provider_id=provider_id,
                base_url=runtime.get("base_url"),
                api_key=runtime.get("api_key"),
                model=model,
                messages=[{"role": "user", "content": f"{prompt}{retry_suffix}"}],
                system_prompt=NOTE_SHEET_EXCEL_IMPORT_SYSTEM_PROMPT,
                response_format="json",
                timeout_seconds=NOTE_SHEET_EXCEL_IMPORT_TIMEOUT_SECONDS,
                extra_providers=tuple(runtime.get("extra_providers") or ()),
            )
            payload = _parse_note_sheet_excel_import_json(str(response.get("content") or ""))
            import_rows, extra_columns = _coerce_note_sheet_excel_import_rows(payload, columns)
            return (
                import_rows,
                extra_columns,
                _normalize_import_message_list(payload.get("warnings")),
                _normalize_import_message_list(payload.get("mapping_notes")),
            )
        except OllamaClientError as exc:
            last_error_status = 502
            last_error_detail = f"模型调用异常：{_normalize_sheet_text(str(exc)) or exc.__class__.__name__}"
            last_error_attempt = attempt
        except HTTPException as exc:
            if exc.status_code not in {502, 422}:
                raise
            last_error_status = exc.status_code
            detail = _normalize_sheet_text(exc.detail)
            if exc.status_code == 422:
                last_error_detail = f"AI 返回数据无效：{detail}"
            else:
                last_error_detail = f"AI 返回解析错误：{detail}"
            last_error_attempt = attempt

        if attempt < attempts:
            time.sleep(NOTE_SHEET_EXCEL_IMPORT_RETRY_DELAY_SECONDS * attempt)

    if not last_error_detail:
        raise HTTPException(status_code=502, detail="AI 导入未完成：没有收到模型响应或解析结果")
    raise HTTPException(
        status_code=last_error_status,
        detail=(
            f"AI 导入未完成：已尝试 {attempts} 次，最后错误发生在第 {last_error_attempt or attempts} 次；"
            f"模型 {provider_id}/{model}；{last_error_detail}"
        ),
    )


def _normalize_table_field_token(value: Any) -> str:
    return re.sub(r"\s+", "", _normalize_sheet_text(value)).lower()


def _find_table_column_index(columns: list[Any], field: str | int | None) -> int | None:
    if isinstance(field, int):
        return field if 0 <= field < len(columns) else None

    field_text = _normalize_sheet_text(field)
    if not field_text:
        return None

    exact_index = _find_column_index(columns, field_text)
    if exact_index is not None:
        return exact_index

    token = _normalize_table_field_token(field_text)
    token_matches = [
        index
        for index, column in enumerate(columns)
        if _normalize_table_field_token(column) == token
    ]
    if len(token_matches) == 1:
        return token_matches[0]

    lesson_match = re.search(r"第\s*0*(?P<number>\d+)\s*课", field_text)
    if lesson_match:
        lesson_number = int(lesson_match.group("number"))
        lesson_tokens = {
            f"第{lesson_number}课",
            f"第{lesson_number:02d}课",
        }
        lesson_matches = [
            index
            for index, column in enumerate(columns)
            if any(token in _normalize_sheet_text(column) for token in lesson_tokens)
        ]
        if len(lesson_matches) == 1:
            return lesson_matches[0]

    contains_matches = [
        index
        for index, column in enumerate(columns)
        if token and token in _normalize_table_field_token(column)
    ]
    if len(contains_matches) == 1:
        return contains_matches[0]

    return None


def _find_bound_column_index(columns: list[Any], header: str, fallback_index: int | None = None) -> int | None:
    header_index = _find_column_index(columns, header)
    if header_index is not None:
        return header_index
    if fallback_index is not None and 0 <= fallback_index < len(columns):
        return fallback_index
    return None


def _get_attendance_link_count_field_insert_index(columns: list[Any], field_key: str) -> int:
    if field_key == "lesson_links":
        clockin_index = _find_column_index(columns, ATTENDANCE_FIELD_BINDINGS["clockin_links"][0])
        if clockin_index is not None:
            return clockin_index
        owner_index = _find_attendance_column_index(columns, "course_owner")
        return min((owner_index + 1) if owner_index is not None else 4, len(columns))

    lesson_index = _find_column_index(columns, ATTENDANCE_FIELD_BINDINGS["lesson_links"][0])
    if lesson_index is not None:
        return min(lesson_index + 1, len(columns))
    owner_index = _find_attendance_column_index(columns, "course_owner")
    return min((owner_index + 1) if owner_index is not None else 4, len(columns))


def _ensure_attendance_link_count_columns(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = _normalize_document_json(document_json)
    for field_key in ("lesson_links", "clockin_links"):
        columns = _normalize_document_columns(next_document)
        header, _fallback_index = ATTENDANCE_FIELD_BINDINGS[field_key]
        if _find_column_index(columns, header) is not None:
            continue
        next_document = _insert_document_column(
            next_document,
            insert_index=_get_attendance_link_count_field_insert_index(columns, field_key),
            header=header,
            width=96,
        )
    return next_document


def _get_next_sunday(today: date | None = None) -> date:
    current = today or date.today()
    days_until_sunday = (6 - current.weekday()) % 7
    if days_until_sunday == 0:
        days_until_sunday = 7
    return current + timedelta(days=days_until_sunday)


def _is_attendance_fanbei_course_type(course_type: str) -> bool:
    return _normalize_sheet_text(course_type) in ATTENDANCE_TEMPLATE_FANBEI_SOURCE_COURSES


def _get_attendance_course_month_start_date(course_type: str, month_date: date) -> date:
    if _is_attendance_fanbei_course_type(course_type):
        return date(month_date.year, month_date.month, ATTENDANCE_TEMPLATE_FANBEI_START_DAY)
    return month_date


def _add_months(value: date, month_delta: int) -> date:
    month_index = value.year * 12 + (value.month - 1) + month_delta
    year = month_index // 12
    month = month_index % 12 + 1
    return date(year, month, value.day)


def _get_next_attendance_fanbei_cycle_date(source_date: date) -> date:
    next_cycle_month = _add_months(source_date.replace(day=ATTENDANCE_TEMPLATE_FANBEI_START_DAY), 1)
    return date(next_cycle_month.year, next_cycle_month.month, ATTENDANCE_TEMPLATE_FANBEI_START_DAY)


def _get_attendance_template_target_date(payload: NoteSheetAttendanceTemplateGenerationRequest | None = None) -> date:
    if payload and payload.target_date is not None:
        if payload.target_year is not None or payload.target_month is not None:
            raise HTTPException(status_code=400, detail="target_date 不能和 target_year/target_month 同时提供")
        parsed_date = _parse_attendance_date_text(payload.target_date)
        if parsed_date is None:
            raise HTTPException(status_code=400, detail="target_date 格式不正确")
        return parsed_date
    if payload and payload.target_year is not None and payload.target_month is not None:
        return date(int(payload.target_year), int(payload.target_month), 1)
    if payload and (payload.target_year is not None or payload.target_month is not None):
        raise HTTPException(status_code=400, detail="target_year 和 target_month 必须同时提供")
    return _get_next_month_first_day()


def _has_attendance_template_target_payload(
    payload: NoteSheetAttendanceTemplateGenerationRequest | None,
) -> bool:
    return bool(
        payload
        and (
            payload.target_date is not None
            or payload.target_year is not None
            or payload.target_month is not None
        )
    )


def _get_attendance_course_template_payload_target_date(
    course_type: str,
    payload: NoteSheetAttendanceCourseTemplateGenerationRequest | None = None,
) -> date:
    target_date = _get_attendance_template_target_date(payload)
    return _get_attendance_course_month_start_date(course_type, target_date)


def _get_attendance_course_template_reference_start_date(
    document_json: dict[str, Any],
    payload: NoteSheetAttendanceCourseTemplateGenerationRequest | None,
    *,
    course_type: str,
) -> date | None:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    start_date_index = _find_attendance_column_index(columns, "start_date")
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    formula_grid_rows = _extract_document_grid_rows(normalized)

    if payload and payload.row_index is not None:
        if payload.row_index >= len(rows):
            return None
        return _extract_attendance_row_start_date(
            _normalize_sheet_row(rows[payload.row_index], len(columns)),
            row_index=payload.row_index,
            columns=columns,
            rows=rows,
            start_date_index=start_date_index,
            reference_row_offset=formula_row_offset,
            grid_rows=formula_grid_rows,
        )

    source = _find_attendance_template_source_row(
        rows,
        columns=columns,
        course_type=course_type,
        target_date=date.max,
        reference_row_offset=formula_row_offset,
        grid_rows=formula_grid_rows,
    )
    return source[2]["date"] if source is not None else None


def _get_attendance_course_template_target_date(
    course_type: str,
    payload: NoteSheetAttendanceCourseTemplateGenerationRequest | None = None,
    document_json: dict[str, Any] | None = None,
) -> date:
    if _has_attendance_template_target_payload(payload):
        return _get_attendance_course_template_payload_target_date(course_type, payload)
    if _is_attendance_fanbei_course_type(course_type):
        source_start_date = (
            _get_attendance_course_template_reference_start_date(
                document_json,
                payload,
                course_type=course_type,
            )
            if document_json is not None
            else None
        )
        if source_start_date is not None:
            return _get_next_attendance_fanbei_cycle_date(source_start_date)
        return _get_attendance_course_month_start_date(course_type, _get_next_month_first_day())
    return _get_next_sunday() if _is_attendance_zen_course_type(course_type) else _get_next_month_first_day()


def _get_attendance_batch_course_targets(target_date: date) -> tuple[tuple[str, date], ...]:
    # 当前月课只有觉观、梵呗初阶；普通念住不自动恢复，梵呗不再分单双月。
    return (("觉观", target_date.replace(day=1)), ("梵呗初阶", target_date.replace(day=9)))


ATTENDANCE_TEMPLATE_SKIP_MONTHS_SETTING_KEY = "attendance_summary.template_skip_months"


def _normalize_attendance_template_skip_course_types(values: Any) -> set[str]:
    if not isinstance(values, list):
        return set()
    return {
        _normalize_sheet_text(value)
        for value in values
        if _normalize_sheet_text(value)
    }


def _read_attendance_template_skip_course_types(session: Session, target_date: date) -> set[str]:
    row = session.get(AppSetting, ATTENDANCE_TEMPLATE_SKIP_MONTHS_SETTING_KEY)
    if row is None or not isinstance(row.value, dict):
        return set()
    month_key = f"{target_date.year:04d}-{target_date.month:02d}"
    return _normalize_attendance_template_skip_course_types(row.value.get(month_key))


def _build_attendance_template_detail_response(
    session: Session,
    document: SheetDocument,
    response_document: dict[str, Any],
    *,
    access: NoteSheetResourceAccess | None = None,
    current_user: User | None = None,
) -> NoteSheetDetailResponse:
    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    paginate_enabled, page_size = _get_document_pagination_settings(response_document)
    if paginate_enabled:
        page_document, pagination = _build_paged_document(response_document, page=1, page_size=page_size)
    else:
        page_document = _normalize_document_json(response_document)
        pagination = None

    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            document_json=page_document,
            pagination=pagination,
            access=access,
        ),
    )


def _is_attendance_summary_document(session: Session, document: SheetDocument) -> bool:
    if int(document.numeric_id or 0) != ATTENDANCE_SUMMARY_SHEET_ID:
        return False

    workbook = session.exec(
        select(WorkbookDocument)
        .where(WorkbookDocument.numeric_id == ATTENDANCE_SUMMARY_WORKBOOK_ID)
        .where(_active_workbook_condition())
    ).first()
    if workbook is None:
        return False

    link = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
    ).first()
    return link is not None


def _repair_attendance_summary_cell_meta(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """修复因插入课程模板导致的 cell_meta/entity_rows 行错位。

    链接已经迁移为行内单元格；这里仅处理样式、动作等表格元数据
    以及实体行编号的旧错位。
    返回 (修复后文档, 是否执行了修复)。
    """
    normalized = _normalize_document_json(document_json)
    if "cell_meta" not in normalized:
        return normalized, False

    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    data_start_row = _normalize_document_data_start_row(normalized)
    cell_meta = dict(normalized["cell_meta"])
    if not isinstance(cell_meta, dict) or not rows:
        return normalized, False

    type_index = _find_attendance_column_index(columns, "course_type")
    start_date_index = _find_attendance_column_index(columns, "start_date")
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    grid_rows = _extract_document_grid_rows(normalized)
    column_count = len(columns)

    # 找到所有本应有模板 target_date 的新插入课程行
    next_month = _get_next_month_first_day()
    targets = _get_attendance_batch_course_targets(next_month)
    new_course_data_indices: list[int] = []
    for course_type, target_date in targets:
        for row_index, row in enumerate(rows):
            row_values = _normalize_sheet_row(row, column_count)
            if type_index is not None and _normalize_sheet_text(row_values[type_index]) != course_type:
                continue
            row_date = _extract_attendance_row_start_date(
                row_values,
                row_index=row_index,
                columns=columns,
                rows=rows,
                start_date_index=start_date_index,
                reference_row_offset=formula_row_offset,
                grid_rows=grid_rows,
            )
            if row_date == target_date:
                new_course_data_indices.append(row_index)
                break

    if not new_course_data_indices:
        return normalized, False

    # 检测错位: 新课程行不应有任何 cell_meta 或 entity_row，如果存在则说明移位未生效
    corrupted = False
    for data_idx in new_course_data_indices:
        doc_row = data_start_row + data_idx
        prefix = f"{doc_row}:"
        if any(key.startswith(prefix) for key in cell_meta):
            corrupted = True
            break

    entity_rows = _extract_document_entity_rows(normalized)
    if not corrupted and entity_rows:
        for data_idx in new_course_data_indices:
            doc_row = data_start_row + data_idx
            if doc_row < len(entity_rows) and _get_document_entity_row_id(entity_rows[doc_row]):
                corrupted = True
                break

    if not corrupted:
        return normalized, False

    # 执行修复: 以正确的 row_offset 重做移位
    # 新课程行一定在数据区最前面（insert_index=0）
    amount = len(new_course_data_indices)
    repaired_meta = _shift_cell_meta_rows_for_insert(
        cell_meta,
        insert_index=0,
        amount=amount,
        row_offset=data_start_row,
    )
    normalized["cell_meta"] = repaired_meta

    # 同步修复 entity_rows: 在 data_start_row 处插入空条目，旧条目后移
    if entity_rows:
        normalized["entity_rows"] = [
            *entity_rows[:data_start_row],
            *([{}] * amount),
            *entity_rows[data_start_row:],
        ]

    return normalized, True


def init_attendance_summary_scheduler() -> None:
    """月末调度已由独立考勤行为树接管，旧 APScheduler 不再注册任务。"""
    return


def shutdown_attendance_summary_scheduler() -> None:
    if attendance_summary_scheduler.running:
        attendance_summary_scheduler.shutdown(wait=False)


def _generate_attendance_next_month_templates(
    document_json: dict[str, Any],
    *,
    target_date: date,
    skip_course_types: set[str] | None = None,
) -> tuple[dict[str, Any], list[NoteSheetAttendanceTemplateActionItem], list[NoteSheetAttendanceTemplateActionItem]]:
    skipped: list[NoteSheetAttendanceTemplateActionItem] = []
    normalized_skip_course_types = {
        _normalize_sheet_text(course_type)
        for course_type in (skip_course_types or set())
        if _normalize_sheet_text(course_type)
    }
    targets: list[tuple[str, date]] = []
    for course_type, course_target_date in _get_attendance_batch_course_targets(target_date):
        if course_type in normalized_skip_course_types:
            skipped.append(NoteSheetAttendanceTemplateActionItem(
                course_type=course_type,
                target_date=course_target_date.isoformat(),
                reason="本月未排课",
            ))
            continue
        targets.append((course_type, course_target_date))
    next_document, generated, generated_skipped = _generate_attendance_course_templates(
        document_json,
        targets=targets,
    )
    return next_document, generated, [*skipped, *generated_skipped]


def _parse_local_workbook_sheet_url(value: Any) -> tuple[int | None, int | None]:
    text = _normalize_sheet_text(value)
    if not text:
        return None, None
    workbook_match = re.search(r"(?:^|/)workbook(?:s)?/(?P<workbook_id>\d+)", text)
    if workbook_match is None:
        return None, None
    sheet_match = re.search(r"(?:[?&]sheet=|/sheet/)(?P<sheet_id>\d+)", text)
    return (
        int(workbook_match.group("workbook_id")),
        int(sheet_match.group("sheet_id")) if sheet_match else None,
    )


def _find_course_template_workbook_by_owner_key(
    session: Session,
    *,
    owner_key: str,
) -> tuple[WorkbookDocument, SheetDocument] | None:
    attendance = session.exec(
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(SheetDocument.owner_type == "course_workbook")
        .where(SheetDocument.owner_key == owner_key)
        .where(SheetDocument.sheet_key == "attendance")
        .where(_active_sheet_condition())
    ).first()
    if attendance is None:
        return None

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(attendance)))
        .order_by(WorkbookSheetLink.created_at)
    ).all()
    if not links:
        return None
    workbook_map = load_workbooks_by_refs(session, [link.workbook_id for link in links])
    workbook = next(
        (
            workbook_map.get(str(link.workbook_id))
            for link in links
            if workbook_map.get(str(link.workbook_id)) is not None
        ),
        None,
    )
    return (workbook, attendance) if workbook is not None else None


def _copy_resource_access_grants(
    session: Session,
    *,
    source_resource_type: str,
    source_resource_id: str,
    target_resource_type: str,
    target_resource_id: str,
    now: float,
) -> None:
    source_grants = session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == source_resource_type)
        .where(ResourceAccessGrant.resource_id == source_resource_id)
    ).all()
    if not source_grants:
        return

    existing = {
        grant.subject_key: grant
        for grant in session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == target_resource_type)
            .where(ResourceAccessGrant.resource_id == target_resource_id)
        ).all()
    }
    for source_grant in source_grants:
        target_grant = existing.get(source_grant.subject_key)
        if target_grant is None:
            target_grant = ResourceAccessGrant(
                resource_type=target_resource_type,
                resource_id=target_resource_id,
                subject_key=source_grant.subject_key,
                subject_type=source_grant.subject_type,
                subject_user_id=source_grant.subject_user_id,
                role=source_grant.role,
                created_at=now,
                updated_at=now,
                updated_by_user_id=source_grant.updated_by_user_id,
            )
        else:
            target_grant.subject_type = source_grant.subject_type
            target_grant.subject_user_id = source_grant.subject_user_id
            target_grant.role = source_grant.role
            target_grant.updated_at = now
            target_grant.updated_by_user_id = source_grant.updated_by_user_id
        session.add(target_grant)


def _should_clear_course_template_sheet_data(source_sheet: SheetDocument) -> bool:
    # This is currently used by the monthly 念住/觉观 workbook generator, where
    # runtime video/clockin URLs must come from the target month. 禅宗/修道班 have
    # different inheritance rules and should get an explicit course-type policy
    # before they reuse this path.
    return True


def _clone_course_template_sheet_document_json(source_sheet: SheetDocument) -> dict[str, Any]:
    if _should_clear_course_template_sheet_data(source_sheet):
        return _clone_sheet_document_json(
            dict(source_sheet.document_json or {}),
            mode="template",
        )
    return _clone_sheet_document_json(
        dict(source_sheet.document_json or {}),
        mode="duplicate",
    )


def _normalize_course_template_refund_header_styles(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = _normalize_document_json(document_json)
    columns = _normalize_document_columns(next_document)
    start_index = _get_column_index(columns, "完成视频数")
    end_index = _get_column_index(columns, "当前应返款")
    if start_index < 0 or end_index < start_index:
        return next_document

    field_row_index = int(next_document.get("field_row_index") or 0)
    note_row_index = max(_normalize_document_data_start_row(next_document) - 1, 0)
    styles_by_row = {
        max(field_row_index - 1, 0): {"background_color": "#FFBA84"},
        field_row_index: {"background_color": "#FFDCC4"},
        note_row_index: {"background_color": "#D8D8D8"},
    }

    cell_meta = deepcopy(dict(next_document.get("cell_meta") or {}))
    changed = False
    for row_index, style in styles_by_row.items():
        for column_index in range(start_index, end_index + 1):
            key = f"{row_index}:{column_index}"
            meta = deepcopy(cell_meta.get(key)) if isinstance(cell_meta.get(key), dict) else {}
            previous_style = meta.get("style") if isinstance(meta.get("style"), dict) else {}
            next_style = dict(previous_style)
            for stale_key in ("background_color", "text_color"):
                next_style.pop(stale_key, None)
            next_style.update(style)
            if next_style != previous_style:
                meta["style"] = next_style
                cell_meta[key] = meta
                changed = True

    if changed:
        next_document = dict(next_document)
        next_document["cell_meta"] = cell_meta

    entity_rows = _extract_document_entity_rows(next_document)
    entity_columns = _extract_document_entity_columns(next_document)
    entity_cells = _extract_document_entity_cells(next_document)
    if entity_rows and entity_columns and entity_cells:
        next_entity_cells = deepcopy(entity_cells)
        for row_index, style in styles_by_row.items():
            if row_index < 0 or row_index >= len(entity_rows):
                continue
            row_id = _get_document_entity_row_id(entity_rows[row_index])
            if not row_id:
                continue
            row_cells = dict(next_entity_cells.get(row_id) or {})
            for column_index in range(start_index, min(end_index + 1, len(entity_columns))):
                column = entity_columns[column_index]
                if not isinstance(column, dict):
                    continue
                column_id = _normalize_sheet_text(column.get("id"))
                if not column_id:
                    continue
                entry = dict(row_cells.get(column_id) or {})
                previous_style = entry.get("style") if isinstance(entry.get("style"), dict) else {}
                next_style = dict(previous_style)
                for stale_key in ("background_color", "text_color"):
                    next_style.pop(stale_key, None)
                next_style.update(style)
                if next_style == previous_style:
                    continue
                entry["style"] = next_style
                row_cells[column_id] = entry
                changed = True
            if row_cells:
                next_entity_cells[row_id] = row_cells
        if changed:
            next_document = dict(next_document)
            next_document["entity_cells"] = next_entity_cells

    return next_document


def _attendance_public_finance_ui_hidden(document_json: dict[str, Any]) -> bool:
    source_meta = document_json.get("source_meta")
    return isinstance(source_meta, dict) and bool(
        source_meta.get(NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_UI_HIDDEN_META_KEY)
    )


def _course_attendance_public_finance_ui_hidden(
    document_json: dict[str, Any],
    *,
    course_title: str = "",
    owner_key: str = "",
) -> bool:
    """Hide public finance fields for explicitly hidden sheets and Fanbei courses."""
    if _attendance_public_finance_ui_hidden(document_json):
        return True

    source_meta = document_json.get("source_meta")
    source_meta = source_meta if isinstance(source_meta, dict) else {}
    course_text = " ".join([
        _normalize_sheet_text(course_title),
        _normalize_sheet_text(owner_key),
        _normalize_sheet_text(source_meta.get("course_name")),
        _normalize_sheet_text(source_meta.get("workbook_title")),
    ])
    return "梵呗" in course_text or "fanbei" in course_text.lower()


def _hide_attendance_public_finance_ui(document_json: dict[str, Any]) -> dict[str, Any]:
    """Keep finance data intact while removing it from the public attendance view."""
    next_document = deepcopy(_normalize_document_json(document_json))
    columns = _normalize_document_columns(next_document)
    if not columns:
        return next_document

    source_meta = dict(next_document.get("source_meta") or {})
    source_meta[NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_UI_HIDDEN_META_KEY] = True
    next_document["source_meta"] = source_meta

    column_configs = deepcopy(dict(next_document.get("column_configs") or {}))
    for header in NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_COLUMNS:
        if header not in columns:
            continue
        config = dict(column_configs.get(header) or {})
        config["hidden"] = True
        column_configs[header] = config

    student_id_config = dict(column_configs.get("学号") or {})
    if "返款" in _normalize_sheet_text(student_id_config.get("note")):
        student_id_config.pop("note", None)
    if student_id_config:
        column_configs["学号"] = student_id_config
    elif "学号" in column_configs:
        column_configs.pop("学号", None)

    completed_video_config = dict(column_configs.get("完成视频数") or {})
    completed_video_config["note"] = NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_NOTE
    column_configs["完成视频数"] = completed_video_config
    clockin_config = dict(column_configs.get("打卡数") or {})
    clockin_config["note"] = NOTE_SHEET_ATTENDANCE_PUBLIC_CLOCKIN_NOTE
    column_configs["打卡数"] = clockin_config
    next_document["column_configs"] = column_configs

    completed_video_index = _get_column_index(columns, "完成视频数")
    clockin_index = _get_column_index(columns, "打卡数")
    field_row_index = int(next_document.get("field_row_index") or 0)
    note_row_index = max(_normalize_document_data_start_row(next_document) - 1, 0)
    replacement_cells: dict[tuple[int, int], Any] = {}
    if completed_video_index >= 0:
        replacement_cells[(max(field_row_index - 1, 0), completed_video_index)] = (
            NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_GROUP_TEXT
        )
        replacement_cells[(note_row_index, completed_video_index)] = (
            NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_NOTE
        )
    if clockin_index >= 0:
        replacement_cells[(note_row_index, clockin_index)] = (
            NOTE_SHEET_ATTENDANCE_PUBLIC_CLOCKIN_NOTE
        )

    header_groups = deepcopy(list(next_document.get("header_groups") or []))
    for group_row in header_groups:
        if not isinstance(group_row, list):
            continue
        column_cursor = 0
        for group_cell in group_row:
            if not isinstance(group_cell, dict):
                column_cursor += 1
                continue
            try:
                colspan = max(int(group_cell.get("colspan") or 1), 1)
            except (TypeError, ValueError):
                colspan = 1
            label = _normalize_sheet_text(group_cell.get("label"))
            if "返款" in label or "促学金" in label or "累计返回" in label:
                group_cell["label"] = (
                    NOTE_SHEET_ATTENDANCE_PUBLIC_PROGRESS_GROUP_TEXT
                    if column_cursor <= completed_video_index < column_cursor + colspan
                    else ""
                )
            column_cursor += colspan
    if header_groups:
        next_document["header_groups"] = header_groups

    grid_rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_grid_rows(next_document)
    ]
    for row_index in range(min(len(grid_rows), _normalize_document_data_start_row(next_document))):
        if row_index == field_row_index:
            continue
        for column_index, cell in enumerate(grid_rows[row_index]):
            text = _normalize_sheet_text(_extract_cell_value(cell))
            if "返款" in text or "促学金" in text or "累计返回" in text:
                replacement_cells.setdefault((row_index, column_index), "")

    for (row_index, column_index), value in replacement_cells.items():
        if row_index < 0 or row_index >= len(grid_rows):
            continue
        grid_rows[row_index][column_index] = value
        next_document = _set_document_entity_cell_value(
            next_document,
            document_row=row_index,
            column_index=column_index,
            value=value,
        )
    next_document["grid_rows"] = grid_rows

    obsolete_merge_starts = {
        (max(field_row_index - 1, 0), completed_video_index),
        (note_row_index, completed_video_index),
        (note_row_index, 1),
    }
    next_document["merged_cells"] = [
        merged
        for merged in list(next_document.get("merged_cells") or [])
        if (
            int(merged.get("row") or 0),
            int(merged.get("col") or 0),
        )
        not in obsolete_merge_starts
    ]
    return next_document


def _normalize_attendance_refund_faq_link(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = deepcopy(document_json)
    columns = _normalize_document_columns(next_document)
    grid_rows = _extract_document_grid_rows(next_document)
    data_start_row = _normalize_document_data_start_row(next_document)
    if not columns or not grid_rows or data_start_row <= 0:
        return next_document

    target_row_index = -1
    target_column_index = -1
    for row_index, row in enumerate(grid_rows[:data_start_row]):
        if not isinstance(row, list):
            continue
        normalized_row = _normalize_sheet_row(row, len(columns))
        for column_index, cell in enumerate(normalized_row):
            if _normalize_sheet_text(_extract_cell_value(cell)) == NOTE_SHEET_ATTENDANCE_REFUND_FAQ_TEXT:
                target_row_index = row_index
                target_column_index = column_index
                break
        if target_row_index >= 0:
            break
    if target_row_index < 0 or target_column_index < 0:
        return next_document

    next_document, changed = _set_header_grid_cell_inline_link(
        next_document,
        row_index=target_row_index,
        column_index=target_column_index,
        text=NOTE_SHEET_ATTENDANCE_REFUND_FAQ_TEXT,
        url=NOTE_SHEET_ATTENDANCE_REFUND_FAQ_URL,
        style=NOTE_SHEET_ATTENDANCE_REFUND_FAQ_LINK_STYLE,
    )
    return next_document if changed else document_json


def _is_plain_attendance_lesson_header(value: Any) -> bool:
    return re.fullmatch(r"第\s*0*\d+\s*课", _normalize_sheet_text(_extract_cell_value(value))) is not None


def _remove_duplicate_plain_lesson_columns(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = _normalize_document_json(document_json)
    columns = _normalize_document_columns(next_document)
    if not columns:
        return next_document

    decorated_lesson_numbers: set[int] = set()
    for column in columns:
        if _is_plain_attendance_lesson_header(column):
            continue
        lesson_number = _attendance_lesson_number_from_text(column)
        if lesson_number is not None:
            decorated_lesson_numbers.add(lesson_number)

    if not decorated_lesson_numbers:
        return next_document

    for index in range(len(columns) - 1, -1, -1):
        if not _is_plain_attendance_lesson_header(columns[index]):
            continue
        lesson_number = _attendance_lesson_number_from_text(columns[index])
        if lesson_number not in decorated_lesson_numbers:
            continue
        next_document = _delete_document_column(next_document, delete_index=index)
        columns = _normalize_document_columns(next_document)
    return next_document


def _strip_course_template_column_header_colors(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = _normalize_document_json(document_json)
    column_configs = next_document.get("column_configs")
    if not isinstance(column_configs, dict):
        return next_document

    next_configs: dict[str, Any] = {}
    changed = False
    for column, config in column_configs.items():
        if not isinstance(config, dict):
            next_configs[column] = config
            continue
        next_config = dict(config)
        for key in ("header_background_color", "header_text_color"):
            if key in next_config:
                next_config.pop(key, None)
                changed = True
        if next_config:
            next_configs[column] = next_config
        else:
            changed = True
    if not changed:
        return next_document
    next_document["column_configs"] = next_configs
    return next_document


def _maybe_materialize_zen_course_data_sheets(
    session: Session,
    *,
    workbook: WorkbookDocument,
    attendance_sheet: SheetDocument,
    course_name: str,
) -> None:
    normalized_course_name = _normalize_sheet_text(course_name)
    if not any(
        keyword in normalized_course_name
        for keyword in ("念住", "觉观", "禅宗", "修道班")
    ):
        return

    from backend.core.attendance.nianzhu_course_sheets import (
        ensure_attendance_course_columns_visible,
        materialize_nianzhu_course_sheets,
    )

    materialize_nianzhu_course_sheets(
        session,
        workbook_id=_require_workbook_numeric_id(workbook),
        attendance_sheet_id=_require_sheet_numeric_id(attendance_sheet),
        course_name=normalized_course_name,
        replace=True,
    )
    _prune_no_attendance_video_config_rows_for_course_template(
        session,
        attendance_sheet=attendance_sheet,
        owner_key=_normalize_sheet_text(attendance_sheet.owner_key),
    )
    # The materialized config sheet is reloaded through its numeric route id on
    # legacy SQLite databases. Persist that numeric-id instance before touching
    # the cloned attendance instance, whose newly allocated id is still a
    # numeric string in the current identity map.
    session.flush()
    attendance_sheet.document_json = _remove_duplicate_plain_lesson_columns(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.document_json, _unhidden_course_columns = ensure_attendance_course_columns_visible(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.document_json = _strip_course_template_column_header_colors(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.document_json = _normalize_course_template_refund_header_styles(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.document_json = _normalize_attendance_feedback_link(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.document_json = _normalize_attendance_refund_faq_link(
        dict(attendance_sheet.document_json or {})
    )
    attendance_sheet.version = max(int(attendance_sheet.version or 1), 1) + 1
    attendance_sheet.updated_at = time.time()
    session.add(attendance_sheet)
    _normalize_no_attendance_color_boundary(session, attendance_sheet)


def _no_attendance_video_column_names(attendance_sheet: SheetDocument) -> set[str]:
    document = _normalize_document_json(dict(attendance_sheet.document_json or {}))
    grid_rows = _extract_document_grid_rows(document)
    if not grid_rows:
        return set()
    field_row_index = int(document.get("field_row_index") or 0)
    note_row_index = max(_normalize_document_data_start_row(document) - 1, 0)
    if field_row_index < 0 or field_row_index >= len(grid_rows) or note_row_index >= len(grid_rows):
        return set()

    field_row = grid_rows[field_row_index]
    note_row = grid_rows[note_row_index]
    result: set[str] = set()
    for column_index, header_cell in enumerate(field_row):
        note_text = _normalize_sheet_text(note_row[column_index] if column_index < len(note_row) else "")
        if "不做考勤" not in note_text:
            continue
        header_text = _normalize_sheet_text(_extract_cell_value(header_cell))
        if header_text:
            result.add(header_text)
    return result


def _cell_background_color(cell_meta: dict[str, Any], row_index: int, column_index: int) -> str:
    meta = cell_meta.get(f"{row_index}:{column_index}")
    if not isinstance(meta, dict):
        return ""
    style = meta.get("style")
    if not isinstance(style, dict):
        return ""
    return _normalize_sheet_text(style.get("background_color"))


def _copy_cell_meta_style(
    cell_meta: dict[str, Any],
    *,
    source_row_index: int,
    source_column_index: int,
    target_row_index: int,
    target_column_index: int,
) -> bool:
    source_meta = cell_meta.get(f"{source_row_index}:{source_column_index}")
    if not isinstance(source_meta, dict):
        return False
    source_style = source_meta.get("style")
    if not isinstance(source_style, dict):
        return False

    target_key = f"{target_row_index}:{target_column_index}"
    target_meta = deepcopy(cell_meta.get(target_key)) if isinstance(cell_meta.get(target_key), dict) else {}
    target_style = target_meta.get("style") if isinstance(target_meta.get("style"), dict) else {}
    if target_style == source_style:
        return False

    target_meta["style"] = deepcopy(source_style)
    cell_meta[target_key] = target_meta
    return True


def _copy_entity_cell_style(
    document: dict[str, Any],
    *,
    source_row_index: int,
    source_column_index: int,
    target_row_index: int,
    target_column_index: int,
) -> bool:
    entity_rows = _extract_document_entity_rows(document)
    entity_columns = _extract_document_entity_columns(document)
    entity_cells = _extract_document_entity_cells(document)
    if (
        source_row_index < 0
        or target_row_index < 0
        or source_column_index < 0
        or target_column_index < 0
        or source_row_index >= len(entity_rows)
        or target_row_index >= len(entity_rows)
        or source_column_index >= len(entity_columns)
        or target_column_index >= len(entity_columns)
        or not entity_cells
    ):
        return False

    source_row_id = _get_document_entity_row_id(entity_rows[source_row_index])
    target_row_id = _get_document_entity_row_id(entity_rows[target_row_index])
    source_column = entity_columns[source_column_index]
    target_column = entity_columns[target_column_index]
    if not isinstance(source_column, dict) or not isinstance(target_column, dict):
        return False
    source_column_id = _normalize_sheet_text(source_column.get("id"))
    target_column_id = _normalize_sheet_text(target_column.get("id"))
    if not source_row_id or not target_row_id or not source_column_id or not target_column_id:
        return False

    source_entry = entity_cells.get(source_row_id, {}).get(source_column_id)
    if not isinstance(source_entry, dict) or not isinstance(source_entry.get("style"), dict):
        return False

    next_entity_cells = dict(entity_cells)
    target_row_cells = dict(next_entity_cells.get(target_row_id) or {})
    target_entry = dict(target_row_cells.get(target_column_id) or {})
    if target_entry.get("style") == source_entry["style"]:
        return False
    target_entry["style"] = deepcopy(source_entry["style"])
    target_row_cells[target_column_id] = target_entry
    next_entity_cells[target_row_id] = target_row_cells
    document["entity_cells"] = next_entity_cells
    return True


def _sheet_header_visual_width(value: Any) -> int:
    text = _normalize_sheet_text(_extract_cell_value(value)).strip() or "列"
    units = sum(
        2 if unicodedata.east_asian_width(character) in {"W", "F", "A"} else 1
        for character in text
    )
    return min(max(int(units * 7 + 34), 88), 360)


def _normalize_attendance_week_header_layout(
    document_json: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Rebuild lesson header widths and colors from the current week spans.

    Attendance templates may be reused across stages whose weekly lesson counts
    differ. Values and merged cells can be replaced safely, but positional
    widths and field-row colors from the old template then cross the new week
    boundaries. The live week merges are the layout authority: expand every
    lesson column for its current title and propagate the style at each new
    group start across that group's current span.
    """
    document = _normalize_document_json(deepcopy(document_json))
    columns = _normalize_document_columns(document)
    grid_rows = _extract_document_grid_rows(document)
    if not columns or not grid_rows:
        return document, {"week_groups": 0, "lesson_columns": 0, "expanded_columns": 0}

    field_row_index = int(document.get("field_row_index") or 0)
    if field_row_index < 0 or field_row_index >= len(grid_rows):
        return document, {"week_groups": 0, "lesson_columns": 0, "expanded_columns": 0}

    week_spans: list[tuple[int, int]] = []
    for merged in _normalize_sheet_merged_cells(
        document.get("merged_cells"),
        row_count=len(grid_rows),
        column_count=len(columns),
    ):
        row_index = int(merged.get("row") or 0)
        column_index = int(merged.get("col") or 0)
        column_span = int(merged.get("colspan") or 1)
        if row_index != 0 or column_span <= 0:
            continue
        label = _normalize_sheet_text(
            _extract_cell_value(grid_rows[0][column_index] if column_index < len(grid_rows[0]) else "")
        )
        if re.fullmatch(r"第\s*\d+\s*周", label) is None:
            continue
        week_spans.append((column_index, min(column_span, len(columns) - column_index)))
    week_spans.sort()
    if not week_spans:
        return document, {"week_groups": 0, "lesson_columns": 0, "expanded_columns": 0}

    widths = list(document.get("column_widths") or [])
    if len(widths) < len(columns):
        widths.extend([88] * (len(columns) - len(widths)))
    widths = widths[: len(columns)]
    cell_meta = deepcopy(dict(document.get("cell_meta") or {}))
    configs = deepcopy(dict(document.get("column_configs") or {}))
    expanded_columns = 0

    for start, span in week_spans:
        for column_index in range(start, start + span):
            measured_width = _sheet_header_visual_width(columns[column_index])
            current_width = widths[column_index] if isinstance(widths[column_index], int | float) else 88
            next_width = max(int(current_width), measured_width)
            if next_width != current_width:
                expanded_columns += 1
            widths[column_index] = next_width

            for row_index in (0, field_row_index):
                _copy_cell_meta_style(
                    cell_meta,
                    source_row_index=row_index,
                    source_column_index=start,
                    target_row_index=row_index,
                    target_column_index=column_index,
                )
                _copy_entity_cell_style(
                    document,
                    source_row_index=row_index,
                    source_column_index=start,
                    target_row_index=row_index,
                    target_column_index=column_index,
                )

            field_meta = cell_meta.get(f"{field_row_index}:{column_index}")
            field_style = field_meta.get("style") if isinstance(field_meta, dict) else None
            config = dict(configs.get(columns[column_index]) or {})
            if isinstance(field_style, dict):
                background = _normalize_sheet_text(field_style.get("background_color"))
                text_color = _normalize_sheet_text(field_style.get("text_color"))
                if background:
                    config["header_background_color"] = background
                if text_color:
                    config["header_text_color"] = text_color
            if config:
                configs[columns[column_index]] = config

    document["column_widths"] = widths
    document["cell_meta"] = cell_meta
    document["column_configs"] = configs
    return document, {
        "week_groups": len(week_spans),
        "lesson_columns": sum(span for _start, span in week_spans),
        "expanded_columns": expanded_columns,
    }


def _normalize_no_attendance_color_boundary(session: Session, attendance_sheet: SheetDocument) -> None:
    document = _normalize_document_json(dict(attendance_sheet.document_json or {}))
    grid_rows = _extract_document_grid_rows(document)
    if not grid_rows:
        return

    field_row_index = int(document.get("field_row_index") or 0)
    note_row_index = max(_normalize_document_data_start_row(document) - 1, 0)
    if field_row_index < 0 or field_row_index >= len(grid_rows) or note_row_index >= len(grid_rows):
        return

    note_row = grid_rows[note_row_index]
    no_attendance_indexes = [
        index
        for index, cell in enumerate(note_row)
        if "不做考勤" in _normalize_sheet_text(cell)
    ]
    if not no_attendance_indexes:
        return

    first_no_attendance_index = min(no_attendance_indexes)
    boundary_previous_index = first_no_attendance_index - 1
    source_index = boundary_previous_index - 1
    if boundary_previous_index < 0 or source_index < 0:
        return

    cell_meta = deepcopy(dict(document.get("cell_meta") or {}))
    changed = False
    for row_index in range(0, note_row_index + 1):
        changed = _copy_cell_meta_style(
            cell_meta,
            source_row_index=row_index,
            source_column_index=source_index,
            target_row_index=row_index,
            target_column_index=boundary_previous_index,
        ) or changed
        changed = _copy_entity_cell_style(
            document,
            source_row_index=row_index,
            source_column_index=source_index,
            target_row_index=row_index,
            target_column_index=boundary_previous_index,
        ) or changed

    if not changed:
        return
    document["cell_meta"] = cell_meta
    attendance_sheet.document_json = document
    attendance_sheet.version = max(int(attendance_sheet.version or 1), 1) + 1
    attendance_sheet.updated_at = time.time()
    session.add(attendance_sheet)


def _prune_no_attendance_video_config_rows_for_course_template(
    session: Session,
    *,
    attendance_sheet: SheetDocument,
    owner_key: str,
) -> None:
    if not owner_key:
        return
    no_attendance_names = _no_attendance_video_column_names(attendance_sheet)
    if not no_attendance_names:
        return
    video_config = session.exec(
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(SheetDocument.owner_type == "course_workbook")
        .where(SheetDocument.owner_key == owner_key)
        .where(SheetDocument.sheet_key == "video_config")
        .where(_active_sheet_condition())
    ).first()
    if video_config is None:
        return
    document = _normalize_document_json(dict(video_config.document_json or {}))
    columns = _normalize_document_columns(document)
    if "lesson_id2" not in columns:
        return
    lesson_url_index = columns.index("lesson_id2")
    lesson_name_index = columns.index("lesson_name") if "lesson_name" in columns else None
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(document)]
    next_rows = [
        row for row in rows
        if _normalize_sheet_text(row[lesson_url_index])
        or lesson_name_index is None
        or _normalize_sheet_text(row[lesson_name_index]) not in no_attendance_names
    ]
    if len(next_rows) == len(rows):
        return
    next_document = dict(document)
    next_document["rows"] = next_rows
    grid_rows = _extract_document_grid_rows(document)
    if grid_rows:
        data_start_row = _normalize_document_data_start_row(document)
        header_rows = [_normalize_sheet_row(row, len(columns)) for row in grid_rows[:data_start_row]]
        next_document["grid_rows"] = [*header_rows, *next_rows]
    video_config.document_json = next_document
    video_config.version = max(int(video_config.version or 1), 1) + 1
    video_config.updated_at = time.time()
    session.add(video_config)


def _activate_attendance_course_workbook(
    session: Session,
    workbook: WorkbookDocument,
) -> dict[str, Any]:
    """Hand one committed course shell to the attendance-owned runtime."""

    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links])
    sheets = [sheet_map.get(str(link.sheet_id)) for link in links]
    sheets = [sheet for sheet in sheets if sheet is not None]
    owner_keys = {str(sheet.owner_key or "").strip() for sheet in sheets if str(sheet.owner_key or "").strip()}
    snapshot = {
        "workbook": {
            "numeric_id": _require_workbook_numeric_id(workbook),
            "title": workbook.title,
            "owner_user_id": workbook.owner_user_id,
            "created_by_user_id": workbook.created_by_user_id,
            "updated_by_user_id": workbook.updated_by_user_id,
            "created_at": workbook.created_at,
            "updated_at": workbook.updated_at,
        },
        "owner_key": next(iter(owner_keys)) if len(owner_keys) == 1 else "",
        "defined_names": _get_workbook_defined_names(session, workbook),
        "sheets": [
            {
                "numeric_id": _require_sheet_numeric_id(sheet),
                "scope": sheet.scope,
                "owner_key": sheet.owner_key,
                "sheet_key": sheet.sheet_key,
                "title": sheet.title,
                "engine": sheet.engine,
                "document_json": dict(sheet.document_json or {}),
                "version": sheet.version,
                "owner_user_id": sheet.owner_user_id,
                "created_by_user_id": sheet.created_by_user_id,
                "updated_by_user_id": sheet.updated_by_user_id,
                "created_at": sheet.created_at,
                "updated_at": sheet.updated_at,
            }
            for sheet in sheets
        ],
    }
    client = LocalAttendanceSheetClient()
    result = client.activate_course_workbook(snapshot)
    from backend.core.attendance.workbook_registry import register_attendance_workbook_sheets
    try:
        # The workbook may only be flushed in the caller's transaction, so the
        # registry must read and write through the same session.
        register_attendance_workbook_sheets(workbook_id=int(workbook.numeric_id), session=session)
    except Exception:
        # The CodeYun shell will roll back with the caller; do not leave a
        # runtime workbook created by this call without its registry entry.
        if result.get("created"):
            client.delete_course_workbook(int(workbook.numeric_id), expected_title=workbook.title)
        raise
    return result


def _clone_attendance_course_template_workbook(
    session: Session,
    *,
    source_workbook_id: int,
    title: str,
    owner_key: str,
    owner_user_id: int | None,
) -> tuple[WorkbookDocument, SheetDocument] | None:
    existing = _find_course_template_workbook_by_owner_key(session, owner_key=owner_key)
    if existing is not None:
        session.flush()
        _activate_attendance_course_workbook(session, existing[0])
        return existing

    source_workbook = session.exec(
        select(WorkbookDocument)
        .where(WorkbookDocument.numeric_id == int(source_workbook_id))
        .where(_active_workbook_condition())
    ).first()
    if source_workbook is None:
        return None

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(source_workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    source_sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links])
    source_sheets = [
        (link, source_sheet_map.get(str(link.sheet_id)))
        for link in links
        if source_sheet_map.get(str(link.sheet_id)) is not None
    ]
    if not source_sheets:
        return None

    now = time.time()
    effective_owner_user_id = owner_user_id or source_workbook.owner_user_id
    workbook_identity = allocate_new_workbook_identity(session)
    workbook = WorkbookDocument(
        id=workbook_identity.primary_id,
        numeric_id=workbook_identity.numeric_id,
        legacy_id=workbook_identity.legacy_id,
        title=_normalize_title(title, default_value="未命名工作簿"),
        owner_user_id=effective_owner_user_id,
        created_by_user_id=effective_owner_user_id,
        updated_by_user_id=effective_owner_user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(workbook)
    session.flush()
    _ensure_workbook_identity(session, workbook)
    _set_workbook_defined_names(session, workbook, _get_workbook_defined_names(session, source_workbook))
    _copy_resource_access_grants(
        session,
        source_resource_type=RESOURCE_TYPE_WORKBOOK,
        source_resource_id=_workbook_resource_id(source_workbook),
        target_resource_type=RESOURCE_TYPE_WORKBOOK,
        target_resource_id=_workbook_resource_id(workbook),
        now=now,
    )

    attendance_sheet: SheetDocument | None = None
    for link, source_sheet in source_sheets:
        if source_sheet is None:
            continue
        cloned_document_json = _clone_course_template_sheet_document_json(source_sheet)
        cloned_document_json.pop("attendance_correction_bases", None)
        if source_sheet.sheet_key == "attendance_corrections":
            from xlsln.kq5034.engine.attendance_corrections import COLUMNS
            cloned_document_json = {
                "columns": COLUMNS, "rows": [], "grid_rows": [COLUMNS],
                "data_start_row": 1, "field_row_index": 0,
            }
        if _normalize_sheet_text(source_sheet.sheet_key) == "attendance":
            cloned_document_json = _adapt_course_template_header_dates(
                cloned_document_json,
                source_owner_key=source_sheet.owner_key,
                target_owner_key=owner_key,
            )
            cloned_document_json = _strip_course_runtime_header_links(cloned_document_json)
            cloned_document_json = _reset_course_template_runtime_header_values(cloned_document_json)
            cloned_document_json = _normalize_course_template_refund_header_styles(cloned_document_json)
            cloned_document_json = _normalize_attendance_feedback_link(cloned_document_json)
            cloned_document_json = _normalize_attendance_refund_faq_link(cloned_document_json)
            cloned_document_json, _header_layout_summary = _normalize_attendance_week_header_layout(
                cloned_document_json,
            )
            if _course_attendance_public_finance_ui_hidden(
                cloned_document_json,
                course_title=title,
                owner_key=owner_key,
            ):
                cloned_document_json = _hide_attendance_public_finance_ui(cloned_document_json)
        elif _normalize_sheet_text(source_sheet.sheet_key) == "registration":
            cloned_document_json, _registration_protocol_changed = _normalize_registration_sheet_protocol_document(
                cloned_document_json,
            )
            cloned_document_json, _registration_header_changed = _normalize_registration_sheet_header_document(
                cloned_document_json,
            )
        document_identity = allocate_new_sheet_identity(session)
        document = SheetDocument(
            id=document_identity.primary_id,
            numeric_id=document_identity.numeric_id,
            legacy_id=document_identity.legacy_id,
            scope=source_sheet.scope,
            owner_type="course_workbook",
            owner_key=owner_key,
            sheet_key=source_sheet.sheet_key,
            title=source_sheet.title,
            engine=source_sheet.engine,
            document_json=cloned_document_json,
            version=1,
            owner_user_id=effective_owner_user_id,
            created_by_user_id=effective_owner_user_id,
            updated_by_user_id=effective_owner_user_id,
            created_at=now,
            updated_at=now,
        )
        session.add(document)
        session.flush()
        ensure_attendance_sheet_anonymous_viewer(session, document)
        _copy_resource_access_grants(
            session,
            source_resource_type=RESOURCE_TYPE_SHEET,
            source_resource_id=_sheet_resource_id(source_sheet),
            target_resource_type=RESOURCE_TYPE_SHEET,
            target_resource_id=_sheet_resource_id(document),
            now=now,
        )
        session.add(
            WorkbookSheetLink(
                workbook_id=_workbook_link_ref(workbook),
                sheet_id=_sheet_link_ref(document),
                order_index=_course_workbook_sheet_order(source_sheet.sheet_key, link.order_index),
                created_at=now,
            )
        )
        if _normalize_sheet_text(source_sheet.sheet_key) == "attendance":
            attendance_sheet = document

    if attendance_sheet is None:
        return None
    _normalize_no_attendance_color_boundary(session, attendance_sheet)
    # Legacy SQLite instances still expose numeric primary keys as ``int`` even
    # though newly allocated resource ids are represented as numeric strings.
    # Flush the cloned attendance document before the materializer reloads the
    # workbook bundle by numeric id; otherwise the final unit of work can contain
    # dirty SheetDocument identities of both types and SQLAlchemy cannot sort
    # them during commit.
    session.flush()
    _maybe_materialize_zen_course_data_sheets(
        session,
        workbook=workbook,
        attendance_sheet=attendance_sheet,
        course_name=title,
    )
    # Keep the cloned string-id documents out of the caller's final flush, where
    # the existing attendance-summary sheet may still carry an integer primary
    # key from the legacy SQLite schema.
    session.flush()
    _activate_attendance_course_workbook(session, workbook)
    return workbook, attendance_sheet


def _materialize_generated_attendance_template_workbooks(
    session: Session,
    *,
    source_document_json: dict[str, Any],
    generated_document_json: dict[str, Any],
    generated: list[NoteSheetAttendanceTemplateActionItem],
    owner_user_id: int | None,
) -> tuple[dict[str, Any], int]:
    if not generated:
        return generated_document_json, 0

    source_document = _normalize_document_json(source_document_json)
    source_columns = _normalize_document_columns(source_document)
    source_rows = _extract_document_rows(source_document)
    source_formula_row_offset = _get_formula_reference_row_offset(source_document)
    source_grid_rows = _extract_document_grid_rows(source_document)

    next_document = _normalize_document_json(generated_document_json)
    next_columns = _normalize_document_columns(next_document)
    next_rows = list(_extract_document_rows(next_document))
    online_sheet_index = _find_attendance_column_index(next_columns, "online_sheet")
    start_date_index = _find_attendance_column_index(next_columns, "start_date")
    if online_sheet_index is None or start_date_index is None:
        return next_document, 0

    materialized = 0
    for item in generated:
        if item.row_index is None or item.row_index < 0 or item.row_index >= len(next_rows):
            continue
        target_row = _normalize_sheet_row(next_rows[item.row_index], len(next_columns))
        if note_sheet_inline_links.inline_cell_link(target_row[online_sheet_index]):
            continue
        target_date = _extract_attendance_row_start_date(
            target_row,
            row_index=item.row_index,
            columns=next_columns,
            rows=next_rows,
            start_date_index=start_date_index,
            reference_row_offset=_get_formula_reference_row_offset(next_document),
            grid_rows=_extract_document_grid_rows(next_document),
        )
        if target_date is None:
            target_date = _parse_attendance_date_text(item.target_date)
        if target_date is None:
            continue

        source = _find_attendance_template_source_row(
            source_rows,
            columns=source_columns,
            course_type=item.course_type,
            target_date=target_date,
            reference_row_offset=source_formula_row_offset,
            grid_rows=source_grid_rows,
        )
        if source is None:
            continue
        source_row_index, _source_row, _source_info = source
        source_online_index = _find_attendance_column_index(source_columns, "online_sheet")
        if source_online_index is None:
            continue
        source_url = _get_document_cell_link_url(source_document, source_row_index, source_online_index)
        source_workbook_id, _source_sheet_id = _parse_local_workbook_sheet_url(source_url)
        if source_workbook_id is None:
            continue

        target_title = _normalize_sheet_text(target_row[online_sheet_index]) or item.course_name
        owner_key = _derive_attendance_course_owner_key(
            target_date=target_date,
            course_type=item.course_type,
            course_name=target_title or item.course_name,
        )
        cloned = _clone_attendance_course_template_workbook(
            session,
            source_workbook_id=source_workbook_id,
            title=target_title or item.course_name,
            owner_key=owner_key,
            owner_user_id=owner_user_id,
        )
        if cloned is None:
            continue
        workbook, attendance_sheet = cloned
        link_url = f"/workbook/{_require_workbook_numeric_id(workbook)}?sheet={_require_sheet_numeric_id(attendance_sheet)}"
        next_rows[item.row_index] = _set_row_cell_value(
            next_rows[item.row_index],
            next_columns,
            online_sheet_index,
            _with_inline_cell_link(target_title or item.course_name, link_url),
        )
        materialized += 1

    if not materialized:
        return next_document, 0
    return _normalize_document_json(_replace_document_data_rows(next_document, next_rows)), materialized


def _materialize_attendance_template_workbooks_for_targets(
    session: Session,
    *,
    source_document_json: dict[str, Any],
    generated_document_json: dict[str, Any],
    generated: list[NoteSheetAttendanceTemplateActionItem],
    targets: list[tuple[str, date]],
    owner_user_id: int | None,
) -> tuple[dict[str, Any], int]:
    if not targets and not generated:
        return generated_document_json, 0

    next_document = _normalize_document_json(generated_document_json)
    columns = _normalize_document_columns(next_document)
    rows = _extract_document_rows(next_document)
    type_index = _find_attendance_column_index(columns, "course_type")
    online_sheet_index = _find_attendance_column_index(columns, "online_sheet")
    start_date_index = _find_attendance_column_index(columns, "start_date")
    if type_index is None or online_sheet_index is None or start_date_index is None:
        return next_document, 0

    formula_row_offset = _get_formula_reference_row_offset(next_document)
    grid_rows = _extract_document_grid_rows(next_document)
    materialize_items = list(generated)
    existing_keys = {
        (item.course_type, _parse_attendance_date_text(item.target_date))
        for item in generated
    }

    for course_type, target_date in targets:
        if (course_type, target_date) in existing_keys:
            continue
        for row_index, raw_row in enumerate(rows):
            row = _normalize_sheet_row(raw_row, len(columns))
            if _normalize_sheet_text(row[type_index]) != course_type:
                continue
            row_date = _extract_attendance_row_start_date(
                row,
                row_index=row_index,
                columns=columns,
                rows=rows,
                start_date_index=start_date_index,
                reference_row_offset=formula_row_offset,
                grid_rows=grid_rows,
            )
            if row_date != target_date:
                continue
            if note_sheet_inline_links.inline_cell_link(row[online_sheet_index]):
                break
            materialize_items.append(NoteSheetAttendanceTemplateActionItem(
                course_type=course_type,
                course_name=_normalize_sheet_text(row[online_sheet_index]),
                target_date=target_date.isoformat(),
                row_index=row_index,
                reason="目标课程已存在，补建工作簿",
            ))
            break

    return _materialize_generated_attendance_template_workbooks(
        session,
        source_document_json=source_document_json,
        generated_document_json=next_document,
        generated=materialize_items,
        owner_user_id=owner_user_id,
    )


def _resolve_attendance_course_template_type(
    document_json: dict[str, Any],
    payload: NoteSheetAttendanceCourseTemplateGenerationRequest,
) -> str:
    if payload.course_type is not None:
        course_type = _normalize_sheet_text(payload.course_type)
        if course_type:
            return course_type

    if payload.row_index is None:
        raise HTTPException(status_code=400, detail="必须提供 row_index 或 course_type")

    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    type_index = _find_attendance_column_index(columns, "course_type")
    if type_index is None:
        raise HTTPException(status_code=400, detail="当前表缺少课程类型字段")
    if payload.row_index >= len(rows):
        raise HTTPException(status_code=400, detail="row_index 超出表格范围")

    row = _normalize_sheet_row(rows[payload.row_index], len(columns))
    course_type = _normalize_sheet_text(row[type_index])
    if not course_type:
        raise HTTPException(status_code=400, detail="选中的课程类型为空")
    return course_type


def _extract_attendance_course_script_token(url: Any) -> str:
    text = _normalize_sheet_text(url)
    if not text:
        return ""

    match = ATTENDANCE_COURSE_SCRIPT_KDOCS_TOKEN_RE.search(text)
    if match:
        return match.group("token")

    tail = text.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    if re.fullmatch(r"[A-Za-z0-9]{8,}", tail):
        return tail
    return ""


def _format_attendance_course_script_prefix(value: date) -> str:
    return f"d{value.year % 100:02d}{value.month:02d}{value.day:02d}"


def _parse_attendance_course_script_stem(stem: str) -> tuple[date, str] | None:
    match = ATTENDANCE_COURSE_SCRIPT_STEM_RE.match(stem)
    if not match:
        return None

    raw_date = match.group("date")
    try:
        parsed_date = date(
            _normalize_two_digit_year(int(raw_date[:2])),
            int(raw_date[2:4]),
            int(raw_date[4:6]),
        )
    except ValueError:
        return None

    body = match.group("body").strip()
    return (parsed_date, body) if body else None


def _parse_attendance_course_text_date(value: Any) -> tuple[date | None, str]:
    text = _normalize_sheet_text(value)
    leading_date = ATTENDANCE_TEMPLATE_LEADING_DATE_RE.match(text)
    if not leading_date:
        chinese_month = re.match(r"^(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<body>.+)$", text)
        if not chinese_month:
            return None, text
        return None, chinese_month.group("body").strip()

    parsed_date = _parse_attendance_date_text(leading_date.group("date"))
    return parsed_date, leading_date.group("body").strip()


def _sanitize_attendance_course_script_body(value: Any) -> str:
    text = _normalize_sheet_text(value)
    text = text.replace("4.5阶", "4点5阶")
    text = ATTENDANCE_COURSE_SCRIPT_INVALID_FILENAME_RE.sub("_", text)
    return text.strip(" .")


def _standardize_attendance_course_script_stem(value: Any) -> str:
    text = _normalize_sheet_text(value)
    if not text:
        return ""

    text = ATTENDANCE_COURSE_SCRIPT_FILE_EXTENSION_RE.sub("", text)
    text = re.sub(r"^\d{2}(\d{6})", r"d\1", text, count=1)
    text = re.sub(r"^(\d{6})(?=\D|$)", r"d\1", text, count=1)
    text = text.replace(".", "点")
    text = ATTENDANCE_COURSE_SCRIPT_INVALID_FILENAME_RE.sub("_", text)
    return text.strip(" .")


def _get_document_cell_link_url(document_json: dict[str, Any], row_index: int, column_index: int) -> str:
    data_start_row = _normalize_document_data_start_row(document_json)
    rows = _extract_document_rows(document_json)
    if 0 <= row_index < len(rows):
        row = _normalize_sheet_row(rows[row_index], len(_normalize_document_columns(document_json)))
        if 0 <= column_index < len(row):
            inline_url = _inline_cell_link_url(row[column_index])
            if inline_url:
                return inline_url
    grid_rows = _extract_document_grid_rows(document_json)
    document_row_index = data_start_row + row_index
    if 0 <= document_row_index < len(grid_rows):
        row = _normalize_sheet_row(grid_rows[document_row_index], len(_normalize_document_columns(document_json)))
        if 0 <= column_index < len(row):
            return _inline_cell_link_url(row[column_index])
    return ""


def _attendance_course_script_dir_candidates() -> list[Path]:
    configured_dir = os.fspath(ATTENDANCE_COURSE_SCRIPT_DIR) != os.fspath(ATTENDANCE_COURSE_SCRIPT_DIR_DEFAULT)
    if configured_dir and ATTENDANCE_COURSE_SCRIPT_DIR.exists() and ATTENDANCE_COURSE_SCRIPT_DIR.is_dir():
        return [ATTENDANCE_COURSE_SCRIPT_DIR]

    candidate_paths = [
        ATTENDANCE_COURSE_SCRIPT_DIR,
        ATTENDANCE_XLPROJECT_SRC_DIR / "xlsln" / "kq5034" / "courses",
        CODEYUN_ROOT.parent / "xlproject" / "src" / "xlsln" / "kq5034" / "courses",
    ]
    candidates: list[Path] = []
    seen: set[str] = set()
    for path in candidate_paths:
        try:
            key = os.fspath(path.resolve())
        except OSError:
            key = os.fspath(path)
        if key in seen:
            continue
        seen.add(key)
        if not path.exists() or not path.is_dir():
            continue
        candidates.append(path)
    return candidates


def _get_attendance_course_script_dir() -> Path:
    return next(
        (path for path in _attendance_course_script_dir_candidates() if path.exists() and path.is_dir()),
        ATTENDANCE_COURSE_SCRIPT_DIR,
    )


def _iter_attendance_course_script_files() -> list[Path]:
    paths: list[Path] = []
    for base_dir in _attendance_course_script_dir_candidates():
        for directory in (base_dir, base_dir / "已完结"):
            if not directory.exists() or not directory.is_dir():
                continue
            paths.extend(path for path in directory.glob("*.py") if _parse_attendance_course_script_stem(path.stem))
    return paths


def _find_attendance_course_script_by_stem(stem: str) -> Path | None:
    filename = f"{stem}.py"
    for base_dir in _attendance_course_script_dir_candidates():
        for directory in (base_dir, base_dir / "已完结"):
            path = directory / filename
            if path.exists() and path.is_file():
                return path
    return None


def _normalize_attendance_zen_stage_tokens(value: str) -> set[str]:
    normalized = value.replace("点", ".")
    tokens: set[str] = set()
    if "4.5阶" in normalized:
        tokens.update({"4.5阶", "4点5阶"})
    for token in ("一阶", "二阶", "三阶", "四阶", "五阶", "二三阶"):
        if token in value:
            tokens.add(token)
    return tokens


def _attendance_course_script_matches_type(course_type: str, script_body: str) -> bool:
    normalized_type = _normalize_sheet_text(course_type)
    normalized_body = _normalize_sheet_text(script_body)
    if not normalized_type or not normalized_body:
        return False

    if "禅宗" in normalized_type:
        if "禅宗" not in normalized_body:
            return False
        stage_tokens = _normalize_attendance_zen_stage_tokens(normalized_type)
        if not stage_tokens:
            return True
        return any(token in normalized_body for token in stage_tokens)

    if normalized_type == "念住":
        return "念住" in normalized_body and "闯关" not in normalized_body
    if normalized_type == "念住闯关":
        return "念住闯关" in normalized_body
    if normalized_type == "觉观":
        return "觉观" in normalized_body
    if normalized_type in {"梵呗初阶", "梵呗增益"}:
        return normalized_type in normalized_body
    return normalized_type in normalized_body


def _find_attendance_course_script_template(
    course_type: str,
    *,
    target_date: date,
    target_stem: str,
    script_files: list[Path] | None = None,
) -> Path | None:
    candidates: list[tuple[int, int, str, Path]] = []
    for path in script_files if script_files is not None else _iter_attendance_course_script_files():
        parsed = _parse_attendance_course_script_stem(path.stem)
        if parsed is None or path.stem == target_stem:
            continue
        script_date, script_body = parsed
        if not _attendance_course_script_matches_type(course_type, script_body):
            continue

        date_delta = abs((script_date - target_date).days)
        future_penalty = 1 if script_date > target_date else 0
        candidates.append((date_delta, future_penalty, path.name, path))

    if not candidates:
        return None
    return min(candidates, key=lambda item: (item[0], item[1], item[2]))[3]


def _build_attendance_course_script_status(
    document_json: dict[str, Any],
    *,
    row_index: int,
    script_files: list[Path] | None = None,
) -> NoteSheetAttendanceCourseScriptStatusItem:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    formula_grid_rows = _extract_document_grid_rows(normalized)
    if row_index < 0 or row_index >= len(rows):
        raise HTTPException(status_code=400, detail="row_index 超出表格范围")

    column_count = len(columns)
    row = _normalize_sheet_row(rows[row_index], column_count)
    type_index = _find_attendance_column_index(columns, "course_type")
    name_index = _find_attendance_column_index(columns, "course_name")
    online_sheet_index = _find_attendance_column_index(columns, "online_sheet")
    start_date_index = _find_attendance_column_index(columns, "start_date")

    if online_sheet_index is None:
        return NoteSheetAttendanceCourseScriptStatusItem(row_index=row_index, reason="当前表缺少在线考勤表字段")

    course_type = _normalize_sheet_text(row[type_index]) if type_index is not None else ""
    course_name = _normalize_sheet_text(row[name_index]) if name_index is not None else ""
    online_sheet = _normalize_sheet_text(row[online_sheet_index])
    url = _get_document_cell_link_url(normalized, row_index, online_sheet_index)

    status = NoteSheetAttendanceCourseScriptStatusItem(
        row_index=row_index,
        course_type=course_type,
        course_name=course_name,
        online_sheet=online_sheet,
        url=url,
    )
    if not course_type:
        status.reason = "课程类型为空"
        return status
    if not online_sheet:
        status.reason = "在线考勤表为空"
        return status
    if not url:
        status.reason = "在线考勤表没有超链接"
        return status

    target_stem = _standardize_attendance_course_script_stem(online_sheet)
    parsed_target_stem = _parse_attendance_course_script_stem(target_stem)
    target_date = parsed_target_stem[0] if parsed_target_stem is not None else None

    if parsed_target_stem is None:
        text_date, text_body = _parse_attendance_course_text_date(online_sheet)
        target_date = text_date
        if target_date is None and start_date_index is not None:
            target_date = _extract_attendance_row_start_date(
                row,
                row_index=row_index,
                columns=columns,
                rows=rows,
                start_date_index=start_date_index,
                reference_row_offset=formula_row_offset,
                grid_rows=formula_grid_rows,
            )
        if target_date is None:
            status.reason = "无法识别课程日期"
            return status

        script_body = _sanitize_attendance_course_script_body(text_body or course_name)
        if not script_body:
            status.reason = "无法识别脚本名称"
            return status

        target_stem = f"{_format_attendance_course_script_prefix(target_date)}{script_body}"

    status.target_stem = target_stem
    status.target_filename = f"{target_stem}.py"

    existing = _find_attendance_course_script_by_stem(target_stem)
    if existing is not None:
        status.exists = True
        status.existing_path = str(existing)
        status.reason = "脚本已存在"
        return status

    source = _find_attendance_course_script_template(
        course_type,
        target_date=target_date,
        target_stem=target_stem,
        script_files=script_files,
    )
    if source is None:
        status.reason = "没有找到同类型脚本模板"
        return status

    status.can_generate = True
    return status


def _resolve_attendance_course_lookup_name(
    document_json: dict[str, Any],
    *,
    row: list[Any],
    row_index: int,
    columns: list[Any],
) -> str:
    normalized = _normalize_document_json(document_json)
    name_index = _find_attendance_column_index(columns, "course_name")
    online_sheet_index = _find_attendance_column_index(columns, "online_sheet")
    start_date_index = _find_attendance_column_index(columns, "start_date")

    course_name = _normalize_sheet_text(row[name_index]) if name_index is not None else ""
    online_sheet = _normalize_sheet_text(row[online_sheet_index]) if online_sheet_index is not None else ""

    standardized_stem = _standardize_attendance_course_script_stem(online_sheet)
    if _parse_attendance_course_script_stem(standardized_stem) is not None:
        return standardized_stem

    text_date, text_body = _parse_attendance_course_text_date(online_sheet)
    target_date = text_date
    if target_date is None and start_date_index is not None:
        rows = _extract_document_rows(normalized)
        target_date = _extract_attendance_row_start_date(
            row,
            row_index=row_index,
            columns=columns,
            rows=rows,
            start_date_index=start_date_index,
            reference_row_offset=_get_formula_reference_row_offset(normalized),
            grid_rows=_extract_document_grid_rows(normalized),
        )
    body = _sanitize_attendance_course_script_body(text_body or course_name)
    if target_date is not None and body:
        return f"{_format_attendance_course_script_prefix(target_date)}{body}"
    return _sanitize_attendance_course_script_body(online_sheet or course_name)


def _extract_attendance_course_script_attendance_url(source_text: str) -> str:
    codeyun_match = ATTENDANCE_COURSE_SCRIPT_CODEYUN_ATTENDANCE_REF_RE.search(source_text)
    if codeyun_match:
        return (
            f"/workbook/{int(codeyun_match.group('workbook_id'))}"
            f"?sheet={int(codeyun_match.group('sheet_id'))}"
        )

    init_token_match = ATTENDANCE_COURSE_SCRIPT_INIT_TOKEN_RE.search(source_text)
    if init_token_match:
        token = init_token_match.group("token").strip()
        return f"https://www.kdocs.cn/l/{token}" if token else ""

    kdocs_match = ATTENDANCE_COURSE_SCRIPT_KDOCS_TOKEN_RE.search(source_text)
    if kdocs_match:
        return f"https://www.kdocs.cn/l/{kdocs_match.group('token')}"
    return ""


def _resolve_attendance_summary_online_sheet_url(
    document_json: dict[str, Any],
    *,
    row: list[Any],
    row_index: int,
    columns: list[Any],
) -> str:
    lookup_name = _resolve_attendance_course_lookup_name(
        document_json,
        row=row,
        row_index=row_index,
        columns=columns,
    )
    if not lookup_name:
        return ""

    script_path = _find_attendance_course_script_by_stem(lookup_name)
    if script_path is None:
        return ""

    try:
        source_text = script_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    return _extract_attendance_course_script_attendance_url(source_text)


def _repair_attendance_summary_online_sheet_links(document_json: dict[str, Any]) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    online_sheet_index = _find_attendance_column_index(columns, "online_sheet")
    if online_sheet_index is None:
        return normalized, 0

    next_rows = list(rows)
    repaired = 0
    for row_index, source_row in enumerate(rows):
        row = _normalize_sheet_row(source_row, len(columns))
        online_sheet = _normalize_sheet_text(row[online_sheet_index])
        if not online_sheet:
            continue
        if _get_document_cell_link_url(normalized, row_index, online_sheet_index):
            continue

        url = _resolve_attendance_summary_online_sheet_url(
            normalized,
            row=row,
            row_index=row_index,
            columns=columns,
        )
        if not url:
            continue

        next_rows[row_index] = _set_row_cell_value(
            source_row,
            columns,
            online_sheet_index,
            _with_inline_cell_link(online_sheet, url),
        )
        repaired += 1

    if not repaired:
        return normalized, 0
    return _normalize_document_json(_replace_document_data_rows(normalized, next_rows)), repaired


def _preserve_attendance_summary_online_sheet_links(
    current_document: dict[str, Any],
    incoming_document: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    normalized_current = _normalize_document_json(current_document)
    normalized_incoming = _normalize_document_json(incoming_document)
    current_columns = _normalize_document_columns(normalized_current)
    incoming_columns = _normalize_document_columns(normalized_incoming)
    current_online_index = _find_attendance_column_index(current_columns, "online_sheet")
    incoming_online_index = _find_attendance_column_index(incoming_columns, "online_sheet")
    if current_online_index is None or incoming_online_index is None:
        return normalized_incoming, 0

    current_rows = _extract_document_rows(normalized_current)
    incoming_rows = _extract_document_rows(normalized_incoming)
    next_rows = list(incoming_rows)
    preserved = 0
    for row_index, incoming_source_row in enumerate(incoming_rows):
        if row_index >= len(current_rows):
            continue
        current_row = _normalize_sheet_row(current_rows[row_index], len(current_columns))
        incoming_row = _normalize_sheet_row(incoming_source_row, len(incoming_columns))
        current_link = note_sheet_inline_links.inline_cell_link(current_row[current_online_index])
        if not current_link or note_sheet_inline_links.inline_cell_link(incoming_row[incoming_online_index]):
            continue

        current_value = _normalize_sheet_text(current_row[current_online_index])
        incoming_value = _normalize_sheet_text(incoming_row[incoming_online_index])
        if not current_value or current_value != incoming_value:
            continue

        next_rows[row_index] = _set_row_cell_value(
            incoming_source_row,
            incoming_columns,
            incoming_online_index,
            note_sheet_inline_links.with_inline_cell_link(incoming_value, current_link),
        )
        preserved += 1

    if not preserved:
        return normalized_incoming, 0
    return _normalize_document_json(_replace_document_data_rows(normalized_incoming, next_rows)), preserved


def _format_attendance_link_count_value(total_count: int, linked_count: int) -> str:
    if total_count <= 0:
        return "0"
    return str(total_count) if linked_count >= total_count else f"{linked_count}/{total_count}"


def _attendance_summary_course_workbook(
    session: Session,
    document_json: dict[str, Any],
    *,
    row: list[Any],
    row_index: int,
    columns: list[Any],
) -> WorkbookDocument:
    online_sheet_index = _find_attendance_column_index(columns, "online_sheet")
    if online_sheet_index is None:
        raise HTTPException(status_code=400, detail="当前表缺少在线考勤表字段")

    url = _get_document_cell_link_url(document_json, row_index, online_sheet_index)
    if not url and online_sheet_index < len(row):
        url = _inline_cell_link_url(row[online_sheet_index])
    workbook_id, _sheet_id = _parse_local_workbook_sheet_url(url)
    if workbook_id is None:
        raise HTTPException(status_code=400, detail="在线考勤表必须关联 CodeYun 课程工作簿")
    return _get_workbook_by_numeric_id_or_404(session, workbook_id)


def _attendance_config_link_count(
    session: Session,
    document_json: dict[str, Any],
    *,
    row: list[Any],
    row_index: int,
    columns: list[Any],
    field_key: Literal["lesson_links", "clockin_links"],
) -> tuple[int, int]:
    workbook = _attendance_summary_course_workbook(
        session,
        document_json,
        row=row,
        row_index=row_index,
        columns=columns,
    )
    if field_key == "lesson_links":
        sheet_key, title = "video_config", "视频配置"
        identity_fields = ("lesson_name", "lesson_id", "lesson_id2")
        url_field = "lesson_id2"
    else:
        sheet_key, title = "clockin_config", "打卡配置"
        identity_fields = ("name", "clockin_id", "url")
        url_field = "url"

    config_sheet = _get_workbook_sheet_by_key_or_title(
        session,
        workbook,
        sheet_key=sheet_key,
        title=title,
    )
    if config_sheet is None:
        raise HTTPException(status_code=404, detail=f"课程工作簿缺少{title}")

    session.expire(config_sheet, ["document_json", "version", "updated_at"])
    config_document = _normalize_document_json(dict(config_sheet.document_json or {}))
    config_columns = _normalize_document_columns(config_document)
    items: list[dict[str, Any]] = []
    for source_row in _extract_document_rows(config_document):
        values = _normalize_sheet_row(source_row, len(config_columns))
        item = dict(zip(config_columns, values))
        if any(_normalize_sheet_text(item.get(field)) for field in identity_fields):
            items.append(item)

    total_count = len(items)
    linked_count = sum(1 for item in items if _normalize_sheet_text(item.get(url_field)))
    return total_count, linked_count


def _update_attendance_link_counts(
    session: Session,
    document_json: dict[str, Any],
    *,
    field_key: Literal["lesson_links", "clockin_links"],
    row_index: int | None = None,
) -> tuple[dict[str, Any], list[NoteSheetAttendanceLinkCountUpdateItem], list[NoteSheetAttendanceLinkCountUpdateItem]]:
    normalized = _ensure_attendance_link_count_columns(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    target_column_index = _find_column_index(columns, ATTENDANCE_FIELD_BINDINGS[field_key][0])
    if target_column_index is None:
        raise HTTPException(status_code=400, detail="当前表缺少链接统计字段")

    if row_index is not None and (row_index < 0 or row_index >= len(rows)):
        raise HTTPException(status_code=400, detail="row_index 超出表格范围")

    row_indices = [row_index] if row_index is not None else list(range(len(rows)))
    next_rows = list(rows)
    updated: list[NoteSheetAttendanceLinkCountUpdateItem] = []
    skipped: list[NoteSheetAttendanceLinkCountUpdateItem] = []

    for source_row_index in row_indices:
        if source_row_index is None:
            continue
        row = _normalize_sheet_row(next_rows[source_row_index], len(columns))
        lookup_name = _resolve_attendance_course_lookup_name(
            normalized,
            row=row,
            row_index=source_row_index,
            columns=columns,
        )
        course_name_index = _find_attendance_column_index(columns, "course_name")
        course_name = _normalize_sheet_text(row[course_name_index]) if course_name_index is not None else ""
        item = NoteSheetAttendanceLinkCountUpdateItem(
            row_index=source_row_index,
            course_name=course_name,
            lookup_name=lookup_name,
        )
        if not lookup_name:
            item.reason = "课程名为空"
            skipped.append(item)
            continue

        total_count, linked_count = _attendance_config_link_count(
            session,
            normalized,
            row=row,
            row_index=source_row_index,
            columns=columns,
            field_key=field_key,
        )
        value = _format_attendance_link_count_value(total_count, linked_count)
        item.total_count = total_count
        item.linked_count = linked_count
        item.value = value
        next_rows[source_row_index] = _set_row_cell_value(
            row,
            columns,
            target_column_index,
            value,
        )
        updated.append(item)

    return _replace_document_data_rows({
        **normalized,
        "columns": columns,
    }, next_rows), updated, skipped


def _list_attendance_course_script_statuses(document_json: dict[str, Any]) -> list[NoteSheetAttendanceCourseScriptStatusItem]:
    normalized = _normalize_document_json(document_json)
    rows = _extract_document_rows(normalized)
    script_files = _iter_attendance_course_script_files()
    statuses: list[NoteSheetAttendanceCourseScriptStatusItem] = []
    for row_index in range(len(rows)):
        status = _build_attendance_course_script_status(
            normalized,
            row_index=row_index,
            script_files=script_files,
        )
        if status.online_sheet or status.url or status.target_filename:
            statuses.append(status)
    return statuses


def _replace_attendance_course_script_token(source_text: str, next_token: str) -> str:
    match = ATTENDANCE_COURSE_SCRIPT_INIT_TOKEN_RE.search(source_text)
    if not match:
        raise HTTPException(status_code=400, detail="脚本模板中没有找到在线表格 token 参数")

    old_token = match.group("token")

    def replace(match_obj: re.Match[str]) -> str:
        return f"{match_obj.group(1)}{match_obj.group('quote')}{next_token}{match_obj.group('quote')}"

    next_text = ATTENDANCE_COURSE_SCRIPT_INIT_TOKEN_RE.sub(replace, source_text, count=1)
    if old_token and old_token != next_token:
        next_text = next_text.replace(old_token, next_token)
    return next_text


def _extract_attendance_course_edition(value: Any) -> str:
    match = ATTENDANCE_COURSE_EDITION_RE.search(_normalize_sheet_text(value))
    return match.group("edition") if match else ""


def _replace_attendance_course_script_product_edition(source_text: str, *target_texts: Any) -> str:
    next_edition = next(
        (edition for edition in (_extract_attendance_course_edition(text) for text in target_texts) if edition),
        "",
    )
    if not next_edition:
        return source_text

    def replace(match_obj: re.Match[str]) -> str:
        product_name = match_obj.group("value")
        if not ATTENDANCE_COURSE_EDITION_RE.search(product_name):
            return match_obj.group(0)

        next_product_name = ATTENDANCE_COURSE_EDITION_RE.sub(
            f"第{next_edition}届",
            product_name,
            count=1,
        )
        return f"{match_obj.group('prefix')}{match_obj.group('quote')}{next_product_name}{match_obj.group('quote')}"

    return ATTENDANCE_COURSE_SCRIPT_PRODUCT_NAME_RE.sub(replace, source_text, count=1)


def _generate_attendance_course_script(
    document_json: dict[str, Any],
    *,
    row_index: int,
) -> NoteSheetAttendanceCourseScriptGenerationResponse:
    course_script_dir = _get_attendance_course_script_dir()
    if not course_script_dir.exists() or not course_script_dir.is_dir():
        raise HTTPException(status_code=400, detail="考勤脚本目录不存在")

    script_files = _iter_attendance_course_script_files()
    status = _build_attendance_course_script_status(
        document_json,
        row_index=row_index,
        script_files=script_files,
    )
    if status.exists:
        raise HTTPException(status_code=409, detail="对应 py 脚本已存在")
    if not status.can_generate or not status.target_stem:
        raise HTTPException(status_code=400, detail=status.reason or "无法生成 py 脚本")

    target_date, _target_body = _parse_attendance_course_script_stem(status.target_stem) or (None, "")
    if target_date is None:
        raise HTTPException(status_code=400, detail="无法识别目标脚本日期")

    source_path = _find_attendance_course_script_template(
        status.course_type,
        target_date=target_date,
        target_stem=status.target_stem,
        script_files=script_files,
    )
    if source_path is None:
        raise HTTPException(status_code=400, detail="没有找到同类型脚本模板")

    next_token = _extract_attendance_course_script_token(status.url)
    if not next_token:
        raise HTTPException(status_code=400, detail="在线考勤表链接不是可识别的 KDocs 链接")

    target_path = course_script_dir / status.target_filename
    if target_path.exists():
        raise HTTPException(status_code=409, detail="对应 py 脚本已存在")

    try:
        source_text = source_path.read_text(encoding="utf-8")
        target_text = _replace_attendance_course_script_token(source_text, next_token)
        target_text = _replace_attendance_course_script_product_edition(
            target_text,
            status.target_stem,
            status.course_name,
            status.online_sheet,
        )
        target_path.write_text(target_text, encoding="utf-8")
        shutil.copystat(source_path, target_path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"写入 py 脚本失败：{exc}") from exc

    status.exists = True
    status.can_generate = False
    status.existing_path = str(target_path)
    status.reason = "脚本已生成"
    return NoteSheetAttendanceCourseScriptGenerationResponse(
        status=status,
        source_filename=source_path.name,
        source_path=str(source_path),
        created_path=str(target_path),
    )


def _is_attendance_script_in_directory(path: Path, directory: Path) -> bool:
    try:
        return path.resolve().parent == directory.resolve()
    except OSError:
        return path.parent == directory


def _organize_attendance_course_scripts(
    document_json: dict[str, Any],
) -> NoteSheetAttendanceCourseScriptOrganizeResponse:
    course_script_dir = _get_attendance_course_script_dir()
    if not course_script_dir.exists() or not course_script_dir.is_dir():
        raise HTTPException(status_code=400, detail="考勤脚本目录不存在")

    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    completed_index = _find_attendance_column_index(columns, "completed_date")
    if completed_index is None:
        raise HTTPException(status_code=400, detail="当前表缺少考勤实际完成结点字段")

    completed_dir = course_script_dir / "已完结"
    moved: list[NoteSheetAttendanceCourseScriptOrganizeItem] = []
    skipped: list[NoteSheetAttendanceCourseScriptOrganizeItem] = []

    for row_index, raw_row in enumerate(rows):
        row = _normalize_sheet_row(raw_row, len(columns))
        completed = bool(_normalize_sheet_text(row[completed_index]))
        status = _build_attendance_course_script_status(normalized, row_index=row_index)
        if not status.target_filename:
            continue

        item = NoteSheetAttendanceCourseScriptOrganizeItem(
            row_index=row_index,
            course_type=status.course_type,
            online_sheet=status.online_sheet,
            target_filename=status.target_filename,
            completed=completed,
        )
        if not status.exists or not status.existing_path:
            item.reason = "脚本不存在"
            skipped.append(item)
            continue

        source_path = Path(status.existing_path)
        desired_dir = completed_dir if completed else course_script_dir
        target_path = desired_dir / status.target_filename
        item.source_path = str(source_path)
        item.target_path = str(target_path)

        if _is_attendance_script_in_directory(source_path, desired_dir):
            item.reason = "位置已正确"
            skipped.append(item)
            continue
        if not source_path.exists() or not source_path.is_file():
            item.reason = "脚本不存在"
            skipped.append(item)
            continue
        if target_path.exists():
            item.reason = "目标位置已存在"
            skipped.append(item)
            continue

        try:
            desired_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source_path), str(target_path))
        except OSError as exc:
            item.reason = f"移动失败：{exc}"
            skipped.append(item)
            continue

        moved.append(item)

    return NoteSheetAttendanceCourseScriptOrganizeResponse(moved=moved, skipped=skipped)


def _get_column_config(document_json: dict[str, Any], column_index: int, columns: list[Any]) -> dict[str, Any]:
    column_configs = document_json.get("column_configs")
    if not isinstance(column_configs, dict) or column_index < 0 or column_index >= len(columns):
        return {}
    config = column_configs.get(str(columns[column_index]))
    return dict(config) if isinstance(config, dict) else {}


def _get_column_value_type(config: dict[str, Any]) -> str:
    value_type = config.get("value_type")
    if value_type in {"multi_text", "number", "percent", "date", "phone"}:
        return str(value_type)
    return "text"


def _extract_sort_cell_value(
    row: Any,
    *,
    row_index: int,
    column_index: int,
    columns: list[Any],
    rows: list[Any],
    reference_row_offset: int = 0,
    grid_rows: list[Any] | None = None,
) -> Any:
    raw_value = _extract_row_cell_value(row, column_index, columns)
    return _evaluate_formula_sort_value(
        raw_value,
        row_index=row_index,
        column_index=column_index,
        rows=rows,
        columns=columns,
        reference_row_offset=reference_row_offset,
        grid_rows=grid_rows,
    )


def _sort_value_is_empty(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _build_sort_key(value: Any, value_type: str) -> tuple[int, Any]:
    if value_type == "date":
        date_value = _parse_date_sort_value(value)
        if date_value is not None:
            return 0, date_value
    if value_type == "number":
        number_value = _parse_number_sort_value(value)
        if number_value is not None:
            return 0, number_value
    if value_type == "percent":
        percent_value = _parse_percent_sort_value(value)
        if percent_value is not None:
            return 0, percent_value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return 0, float(value)
    return 1, _natural_sort_key("" if value is None else str(value).strip())


def _sort_sheet_document_rows(
    document_json: dict[str, Any],
    *,
    column_index: int,
    direction: Literal["asc", "desc"],
) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    all_rows = _extract_document_rows(normalized)
    columns = list(normalized.get("columns") or [])
    data_start_row = _normalize_document_data_start_row(normalized)
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    formula_grid_rows = _extract_document_grid_rows(normalized)
    merged_cells = normalized.get("merged_cells")
    if isinstance(merged_cells, list):
        for cell in merged_cells:
            if not isinstance(cell, dict):
                continue
            if int(cell.get("row") or 0) >= data_start_row and int(cell.get("rowspan") or 1) > 1:
                raise HTTPException(status_code=400, detail="数据区存在跨行合并，不能排序")
    column_config = _get_column_config(normalized, column_index, columns)
    column_value_type = _get_column_value_type(column_config)

    sortable_rows: list[tuple[int, Any]] = []
    empty_value_rows: list[tuple[int, Any]] = []
    blank_rows: list[tuple[int, Any]] = []

    for row_index, row in enumerate(all_rows):
        if isinstance(row, list):
            row_values = row
        elif isinstance(row, dict):
            row_values = list(row.values())
        else:
            row_values = []
        if not any(str(cell or "").strip() for cell in row_values):
            blank_rows.append((row_index, row))
            continue

        cell_value = _extract_sort_cell_value(
            row,
            row_index=row_index,
            column_index=column_index,
            columns=columns,
            rows=all_rows,
            reference_row_offset=formula_row_offset,
            grid_rows=formula_grid_rows,
        )
        if _sort_value_is_empty(cell_value):
            empty_value_rows.append((row_index, row))
        else:
            sortable_rows.append((row_index, row))

    sorted_rows = sorted(
        sortable_rows,
        key=lambda item: _build_sort_key(
            _extract_sort_cell_value(
                item[1],
                row_index=item[0],
                column_index=column_index,
                columns=columns,
                rows=all_rows,
                reference_row_offset=formula_row_offset,
                grid_rows=formula_grid_rows,
            ),
            column_value_type,
        ),
        reverse=direction == "desc",
    )
    ordered_rows = [
        *sorted_rows,
        *empty_value_rows,
        *blank_rows,
    ]
    row_index_map = {
        source_index: target_index
        for target_index, (source_index, _row) in enumerate(ordered_rows)
    }

    next_rows = [
        _remap_row_formula_cell_references(
            row,
            columns=columns,
            row_index_map=row_index_map,
            row_index_offset=formula_row_offset,
        )
        for _source_index, row in ordered_rows
    ]
    next_document = _replace_document_data_rows(normalized, next_rows)
    if isinstance(normalized.get("cell_meta"), dict):
        next_document["cell_meta"] = _remap_cell_meta_rows(
            normalized.get("cell_meta"),
            row_index_map,
            row_offset=_normalize_document_data_start_row(normalized),
        )
    return next_document


def _ensure_workbook_identity(session: Session, workbook: WorkbookDocument) -> int:
    return ensure_resource_identity(
        session,
        RESOURCE_TYPE_WORKBOOK,
        str(getattr(workbook, "legacy_id", None) or workbook.id),
        None,
    )


def _sheet_link_ref(document: SheetDocument) -> str:
    return _sheet_resource_id(document)


def _workbook_link_ref(workbook: WorkbookDocument) -> str:
    return _workbook_resource_id(workbook)


def _deleted_sheet_condition():
    return SheetDocument.deleted_at > 0


def _check_sheet_base_version(document: SheetDocument, base_version: int | None) -> None:
    if base_version is not None and int(base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="工作表数据已由其他页面或系统任务更新，请刷新后重试")


def _deleted_workbook_condition():
    return WorkbookDocument.deleted_at > 0


def _delete_resource_access_grants(
    session: Session,
    *,
    resource_type: str,
    resource_ids: list[str],
) -> None:
    if not resource_ids:
        return
    session.exec(
        delete(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == resource_type)
        .where(ResourceAccessGrant.resource_id.in_(resource_ids))
    )


def _get_sheet_ids_owned_only_by_workbook(
    session: Session,
    *,
    workbook_id: str,
    sheet_ids: list[str],
) -> list[str]:
    if not sheet_ids:
        return []

    sheet_map = load_sheets_by_refs(session, sheet_ids)
    unique_sheets = {str(sheet.id): sheet for sheet in sheet_map.values()}.values()
    sheet_refs = sorted({ref for sheet in unique_sheets for ref in sheet_ref_aliases(sheet)})
    if not sheet_refs:
        return []
    workbook_map = load_workbooks_by_refs(session, [workbook_id])
    workbook_refs = {
        ref
        for workbook in {str(workbook.id): workbook for workbook in workbook_map.values()}.values()
        for ref in workbook_ref_aliases(workbook)
    } or {str(workbook_id)}
    links = session.exec(
        select(WorkbookSheetLink).where(WorkbookSheetLink.sheet_id.in_(sheet_refs))
    ).all()
    linked_workbook_map = load_workbooks_by_refs(session, [link.workbook_id for link in links])
    link_counts: dict[str, int] = {}
    target_sheet_ids: set[str] = set()
    for link in links:
        sheet = sheet_map.get(str(link.sheet_id))
        linked_workbook = linked_workbook_map.get(str(link.workbook_id))
        if sheet is None or linked_workbook is None:
            continue
        sheet_id = str(sheet.id)
        link_counts[sheet_id] = link_counts.get(sheet_id, 0) + 1
        if str(link.workbook_id) in workbook_refs:
            target_sheet_ids.add(sheet_id)
    return [
        str(sheet.id)
        for sheet in {str(sheet.id): sheet for sheet in sheet_map.values()}.values()
        if link_counts.get(str(sheet.id), 0) <= 1
        and str(sheet.id) in target_sheet_ids
    ]


def _serialize_sheet_detail_from_page_snapshot(
    document: SheetDocument,
    snapshot: SheetPageSnapshot,
    *,
    access: NoteSheetResourceAccess,
) -> dict[str, Any]:
    pagination = (
        NoteSheetPaginationResponse.model_validate(snapshot.pagination_json)
        if isinstance(snapshot.pagination_json, dict)
        else None
    )
    workbook_items = [
        WorkbookRefItem.model_validate(item)
        for item in (snapshot.workbook_items_json or [])
        if isinstance(item, dict)
    ]
    return _serialize_sheet_detail(
        document,
        workbook_items=workbook_items,
        parent_workbook_id=snapshot.parent_workbook_id,
        document_json=dict(snapshot.document_json or {}),
        pagination=pagination,
        access=access,
        defined_names_context=(
            dict(snapshot.defined_names_context_json)
            if isinstance(snapshot.defined_names_context_json, dict)
            else None
        ),
    )


def _require_note_sheets_feature(session: Session, current_user: User) -> None:
    ensure_feature_access(session, feature_key="notes.sheets", current_user=current_user)


def _get_optional_trusted_device(
    authorization: str | None = Header(default=None),
    x_device_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
    sec_websocket_protocol: str | None = Header(default=None),
) -> Any | None:
    final_token = extract_api_token(
        authorization=authorization,
        x_device_token=x_device_token,
        token=token,
        sec_websocket_protocol=sec_websocket_protocol,
    )
    if not final_token:
        return None

    try:
        return validate_api_token_value(final_token)
    except HTTPException:
        return None


def _get_note_sheet_for_table_or_404(
    session: Session,
    current_user: User | None,
    trusted_device: Any | None,
    sheet_id: int,
    *,
    required_role: Literal["viewer", "editor", "manager"] = "viewer",
    workbook_id: int | None = None,
) -> tuple[SheetDocument, NoteSheetResourceAccess, WorkbookDocument | None]:
    if trusted_device is None:
        return _get_note_sheet_or_404(
            session,
            current_user,
            sheet_id,
            required_role=required_role,
            workbook_id=workbook_id,
        )

    document = _get_sheet_by_numeric_id_or_404(session, sheet_id)
    workbook = _get_workbook_by_numeric_id_or_404(session, workbook_id) if workbook_id is not None else None
    if workbook is not None:
        link = session.exec(
            select(WorkbookSheetLink)
            .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
            .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
        ).first()
        if link is None:
            raise HTTPException(status_code=404, detail="工作簿中不存在该工作表")

    access = _apply_sheet_specific_access_capabilities(_build_resource_access("manager"), document)
    _require_resource_access(access, required_role)
    return document, access, workbook


def _get_workbook_or_404(
    session: Session,
    current_user: User | None,
    workbook_id: int,
    *,
    required_role: Literal["viewer", "editor", "manager"] = "viewer",
) -> tuple[WorkbookDocument, NoteSheetResourceAccess]:
    workbook = _get_workbook_by_numeric_id_or_404(session, workbook_id)
    access = _resolve_workbook_resource_access(session, workbook, current_user)
    _require_resource_access(access, required_role)
    return workbook, access


def _format_note_sheet_server_timing(timings: list[tuple[str, float]]) -> str:
    return ", ".join(
        f"{name};dur={duration_ms:.1f}"
        for name, duration_ms in timings
    )


def _parse_table_cell_reference(cell: str) -> tuple[int, int]:
    match = A1_CELL_REFERENCE_RE.match(str(cell or ""))
    if not match:
        raise HTTPException(status_code=400, detail=f"无法解析单元格坐标: {cell}")
    column_index = _excel_column_index(match.group("column"))
    if column_index is None:
        raise HTTPException(status_code=400, detail=f"无法解析单元格列: {cell}")
    return int(match.group("row")), column_index


def _table_sheet_row_to_data_index(sheet_row: int, data_start_row: int) -> int:
    return int(sheet_row) - int(data_start_row) - 1


def _table_data_index_to_sheet_row(row_index: int, data_start_row: int) -> int:
    return int(data_start_row) + int(row_index) + 1


def _table_row_to_mapping(
    row: Any,
    *,
    row_index: int,
    data_start_row: int,
    columns: list[str],
) -> dict[str, Any]:
    values = _normalize_sheet_row(row, len(columns))
    item = {
        "_row_index": row_index,
        "_sheet_row": _table_data_index_to_sheet_row(row_index, data_start_row),
    }
    for column_index, column in enumerate(columns):
        item[str(column)] = values[column_index] if column_index < len(values) else ""
    return item


def _build_table_defined_name_values(
    *,
    text_grid: list[list[Any]],
    defined_names: dict[str, str] | None,
) -> dict[str, Any]:
    if not defined_names:
        return {}
    cache: dict[tuple[int, int], Any] = {}
    values: dict[str, Any] = {}
    for name in defined_names:
        try:
            values[name] = _evaluate_table_formula_expr(
                name,
                grid_rows=text_grid,
                cache=cache,
                defined_names=defined_names,
            )
        except Exception:
            continue
    return values


def _build_note_sheet_table_response(
    document: SheetDocument,
    *,
    workbook: WorkbookDocument | None = None,
    include_grid: bool = False,
    value_mode: Literal["text", "raw"] = "text",
    defined_names: dict[str, str] | None = None,
) -> NoteSheetTableResponse:
    normalized = _normalize_document_json(dict(document.document_json or {}))
    if _is_registration_sheet(document):
        normalized, _registration_header_changed = _normalize_registration_sheet_header_document(normalized)
    normalized, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(normalized)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    data_start_row = _normalize_document_data_start_row(normalized)
    field_row_index = int(normalized.get("field_row_index") or 0)
    raw_grid_rows = _extract_document_grid_rows(normalized)
    response_rows = rows
    response_grid_rows = raw_grid_rows
    defined_name_values: dict[str, Any] = {}
    if value_mode == "text":
        text_grid = _build_table_text_grid(normalized, columns=columns, rows=rows, defined_names=defined_names)
        defined_name_values = _build_table_defined_name_values(text_grid=text_grid, defined_names=defined_names)
        response_rows = text_grid[data_start_row:data_start_row + len(rows)]
        if raw_grid_rows:
            response_grid_rows = text_grid[:len(raw_grid_rows)]
    table_rows = [
        _table_row_to_mapping(
            row,
            row_index=row_index,
            data_start_row=data_start_row,
            columns=columns,
        )
        for row_index, row in enumerate(response_rows)
    ]
    grid_rows = [
        _normalize_sheet_row(row, len(columns))
        for row in response_grid_rows
    ] if include_grid else []
    return NoteSheetTableResponse(
        id=_require_sheet_numeric_id(document),
        workbook_id=_require_workbook_numeric_id(workbook) if workbook is not None else None,
        workbook_title=_normalize_sheet_text(workbook.title) if workbook is not None else "",
        title=document.title,
        version=int(document.version or 1),
        value_mode=value_mode,
        columns=columns,
        rows=table_rows,
        row_count=len(rows),
        data_start_row=data_start_row,
        field_row_index=field_row_index,
        grid_rows=grid_rows,
        defined_name_values=defined_name_values,
    )


def _resolve_workbook_for_sheet(
    session: Session,
    document: SheetDocument,
    workbook: WorkbookDocument | None,
) -> WorkbookDocument | None:
    if workbook is not None:
        return workbook
    workbooks = _get_workbooks_for_sheet(session, document)
    return workbooks[0] if workbooks else None


def _build_registration_phone_map(registration_document: SheetDocument | None) -> dict[str, str]:
    if registration_document is None:
        return {}
    registration_json = _normalize_document_json(dict(registration_document.document_json or {}))
    registration_columns = _normalize_document_columns(registration_json)
    sequence_index = _get_column_index(registration_columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    phone_index = _get_column_index(registration_columns, "手机号")
    if sequence_index < 0 or phone_index < 0:
        return {}

    phone_map: dict[str, str] = {}
    for raw_row in _extract_document_rows(registration_json):
        row = _normalize_sheet_row(raw_row, len(registration_columns))
        student_id = _normalize_sheet_text(row[sequence_index])
        phone = _strip_legacy_text_prefix(row[phone_index])
        if student_id and phone:
            phone_map[student_id] = phone
    return phone_map


def _attendance_export_columns(columns: list[str]) -> list[str]:
    export_columns = [column for column in columns if column != "手机号"]
    nickname_index = _get_column_index(export_columns, "昵称")
    if nickname_index >= 0:
        export_columns.insert(nickname_index + 1, "手机号")
    return export_columns


def _attendance_export_rows(
    table: NoteSheetTableResponse,
    *,
    phone_map: dict[str, str],
) -> list[list[Any]]:
    source_columns = table.columns
    export_columns = _attendance_export_columns(source_columns)
    student_id_column = "学号"
    rows: list[list[Any]] = []
    for item in table.rows:
        student_id = _normalize_sheet_text(item.get(student_id_column))
        if not student_id and not _normalize_sheet_text(item.get("姓名")) and not _normalize_sheet_text(item.get("昵称")):
            continue
        row_values: list[Any] = []
        for column in export_columns:
            if column == "手机号":
                value = phone_map.get(student_id, "")
            else:
                value = item.get(column, "")
            row_values.append(value)
        rows.append(row_values)
    return rows


def _normalize_attendance_export_cell(value: Any) -> Any:
    value = _extract_cell_value(value)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return value
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _build_attendance_export_workbook_bytes(
    table: NoteSheetTableResponse,
    *,
    phone_map: dict[str, str],
) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="服务端缺少 openpyxl，无法导出 Excel") from exc

    export_columns = _attendance_export_columns(table.columns)
    export_rows = _attendance_export_rows(table, phone_map=phone_map)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "考勤表"
    header_fill = PatternFill(fill_type="solid", fgColor="D9E1F2")
    for column_index, header in enumerate(export_columns, start=1):
        cell = worksheet.cell(row=1, column=column_index, value=header)
        cell.font = Font(bold=True)
        cell.fill = header_fill
    for row_index, row in enumerate(export_rows, start=2):
        for column_index, value in enumerate(row, start=1):
            header = export_columns[column_index - 1]
            cell = worksheet.cell(row=row_index, column=column_index, value=_normalize_attendance_export_cell(value))
            if header in {"手机号", "学号", "微信支付订单号", "商户订单号"}:
                cell.number_format = "@"

    for column_index, header in enumerate(export_columns, start=1):
        values = [header, *[str(row[column_index - 1] or "") for row in export_rows[:200]]]
        width = min(max(max((len(value) for value in values), default=0) + 2, 10), 32)
        worksheet.column_dimensions[get_column_letter(column_index)].width = width

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _attendance_export_filename(workbook: WorkbookDocument | None, document: SheetDocument) -> str:
    base_title = _normalize_sheet_text(workbook.title if workbook is not None else "") or _normalize_sheet_text(document.title)
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", base_title).strip() or "考勤表"
    suffix = "" if safe_title.endswith("考勤表") else "_考勤表"
    return f"{safe_title}{suffix}.xlsx"


# 线上表格的表头/备注行样式写在前端 CSS（sheet-grid-header-cell /
# sheet-grid-note-header-cell）里，文档本身只存颜色，所以导出必须按同样的
# 规则补齐字体、粗细和对齐，否则 Excel 会退回默认的宋体左下角排版。
SHEET_EXPORT_FONT_NAME = "Microsoft YaHei"
SHEET_EXPORT_MONOSPACE_FONT_NAME = "Consolas"
SHEET_EXPORT_DEFAULT_FONT_SIZE = 10.5  # 正文 14px
SHEET_EXPORT_NOTE_FONT_SIZE = 9  # 备注行 12px
SHEET_EXPORT_PIXELS_PER_POINT = 0.75
SHEET_EXPORT_NOTE_TEXT_COLOR = "5F6368"
SHEET_EXPORT_NOTE_BACKGROUND_COLOR = "F2F2F2"
SHEET_EXPORT_LINK_TEXT_COLOR = "0563C1"
SHEET_EXPORT_QUALIFIED_HEADER = "考试资格"
SHEET_EXPORT_QUALIFIED_VALUE = "是"
SHEET_EXPORT_QUALIFIED_BACKGROUND_COLOR = "80FF80"
# 线上行高来自前端布局：表头三行固定，数据行按单行高度算，多行内容由布局再撑高。
SHEET_EXPORT_HEADER_ROW_HEIGHTS_PX = {"group": 32, "field": 36, "note": 92}
SHEET_EXPORT_TABLE_LINE_HEIGHT_PX = 20
SHEET_EXPORT_CELL_VERTICAL_PADDING_PX = 4
SHEET_EXPORT_CELL_HORIZONTAL_PADDING_PX = 8
SHEET_EXPORT_CELL_BORDER_WIDTH_PX = 1
SHEET_EXPORT_DEFAULT_COLUMN_WIDTH_PX = 88
SHEET_EXPORT_DEFAULT_COLUMN_FONT_SIZE_PX = 13
SHEET_EXPORT_HORIZONTAL_ALIGNMENTS = {"left", "center", "right", "justify"}
SHEET_EXPORT_VERTICAL_ALIGNMENTS = {
    "top": "top",
    "middle": "center",
    "center": "center",
    "bottom": "bottom",
    "justify": "justify",
}


def _sheet_export_row_role(row_index: int, *, field_row_index: int, data_start_row: int) -> str:
    """Classify one grid row the way the online sheet does.

    ``group``/``field`` rows render bold and centered, the note row renders as
    smaller grey text, and everything from ``data_start_row`` on is data.
    """
    if row_index < 0 or row_index >= data_start_row:
        return "data"
    if row_index == field_row_index:
        return "field"
    if row_index > field_row_index:
        return "note"
    return "group"


def _sheet_export_font_name(value: Any) -> str:
    """Map the document's font tokens to real font names (``default`` is not a font)."""
    if _normalize_sheet_text(value) == "monospace":
        return SHEET_EXPORT_MONOSPACE_FONT_NAME
    return SHEET_EXPORT_FONT_NAME


def _sheet_export_conditional_background(header: str, text_value: str) -> str | None:
    """Mirror the sheet's own 考试资格 highlight (前端 getConditionalCellBackgroundColor)."""
    if _normalize_sheet_text(header) == SHEET_EXPORT_QUALIFIED_HEADER and text_value == SHEET_EXPORT_QUALIFIED_VALUE:
        return SHEET_EXPORT_QUALIFIED_BACKGROUND_COLOR
    return None


def _sheet_export_font_size(value: Any, *, is_note_row: bool) -> float:
    """Cell font sizes are stored in CSS pixels while Excel works in points."""
    if isinstance(value, int | float) and float(value) > 0:
        return float(value) * SHEET_EXPORT_PIXELS_PER_POINT
    return SHEET_EXPORT_NOTE_FONT_SIZE if is_note_row else SHEET_EXPORT_DEFAULT_FONT_SIZE


def _sheet_export_column_wraps(config: dict[str, Any]) -> bool:
    """Only columns explicitly set to ``wrap`` wrap text.

    The online sheet defaults every column to ``single_line`` (nowrap + ellipsis),
    so an unconfigured column must not wrap in the export either.
    """
    return _normalize_sheet_text(config.get("display_mode")) == "wrap"


def _sheet_export_cell_wrap_text(role: str, config: dict[str, Any]) -> bool:
    """Mirror the online cell meta: field names are nowrap, notes and wrap columns wrap."""
    if role == "field":
        return False
    if role in {"group", "note"}:
        return True
    return _sheet_export_column_wraps(config)


def _sheet_export_text_width_px(text: str, glyph_px: float) -> float:
    """Estimate rendered width: full-width glyphs take a glyph, half-width ~60%.

    The online layout measures text with a canvas; this estimate only has to be
    conservative enough to decide whether a cell still fits on one line.
    """
    width = 0.0
    for char in text:
        width += glyph_px if unicodedata.east_asian_width(char) in {"W", "F", "A"} else glyph_px * 0.6
    return width


def _sheet_export_wrapped_line_count(text: str, available_px: float, glyph_px: float) -> int:
    """Estimated line count for one cell, never below one line."""
    lines = 0
    for segment in text.split("\n"):
        width = _sheet_export_text_width_px(segment, glyph_px)
        lines += max(1, ceil(width / max(available_px, 1.0)))
    return max(lines, 1)


def _sheet_export_data_row_height_px(
    row: list[Any],
    *,
    columns: list[str],
    document_json: dict[str, Any],
) -> float:
    """Return the row height in pixels, following the online layout rules.

    The online sheet sizes every row itself (single line height, or the wrapped
    line count), so the export does the same instead of mixing explicit and
    auto-fitted heights. The width estimate is deliberately generous: a slightly
    taller row beats a clipped one.
    """
    configs = document_json.get("column_configs")
    configs = configs if isinstance(configs, dict) else {}
    widths = document_json.get("column_widths")
    widths = widths if isinstance(widths, list) else []
    content_height = SHEET_EXPORT_TABLE_LINE_HEIGHT_PX

    for index, header in enumerate(columns):
        config = configs.get(header)
        config = config if isinstance(config, dict) else {}
        font_size = config.get("font_size")
        resolved_font = (
            float(font_size)
            if isinstance(font_size, int | float) and float(font_size) > 0
            else SHEET_EXPORT_DEFAULT_COLUMN_FONT_SIZE_PX
        )
        if resolved_font == SHEET_EXPORT_DEFAULT_COLUMN_FONT_SIZE_PX:
            line_height = SHEET_EXPORT_TABLE_LINE_HEIGHT_PX
        else:
            line_height = ceil(resolved_font * 1.45)
        content_height = max(content_height, line_height)

        text = _normalize_sheet_text(_extract_cell_value(row[index] if index < len(row) else ""))
        if not text or not _sheet_export_column_wraps(config):
            continue
        glyph_px = 14.0 if resolved_font == SHEET_EXPORT_DEFAULT_COLUMN_FONT_SIZE_PX else resolved_font
        width = widths[index] if index < len(widths) else None
        width = float(width) if isinstance(width, int | float) and float(width) > 0 else SHEET_EXPORT_DEFAULT_COLUMN_WIDTH_PX
        available = max(width - SHEET_EXPORT_CELL_HORIZONTAL_PADDING_PX * 2, 12.0)
        content_height = max(content_height, _sheet_export_wrapped_line_count(text, available, glyph_px) * line_height)

    return content_height + SHEET_EXPORT_CELL_VERTICAL_PADDING_PX * 2 + SHEET_EXPORT_CELL_BORDER_WIDTH_PX


def _sheet_export_row_heights(
    rows: list[Any],
    *,
    columns: list[str],
    document_json: dict[str, Any],
) -> dict[int, float]:
    """Row heights in points, mirroring the online sheet layout."""
    field_row_index = int(document_json.get("field_row_index") or 0)
    data_start_row = _normalize_document_data_start_row(document_json)
    manual_heights = document_json.get("row_heights")
    manual_heights = manual_heights if isinstance(manual_heights, list) else []

    heights: dict[int, float] = {}
    for grid_row_index, raw_row in enumerate(rows):
        manual = manual_heights[grid_row_index] if grid_row_index < len(manual_heights) else None
        if isinstance(manual, int | float) and float(manual) > 0:
            heights[grid_row_index + 1] = float(manual) * SHEET_EXPORT_PIXELS_PER_POINT
            continue
        role = _sheet_export_row_role(
            grid_row_index,
            field_row_index=field_row_index,
            data_start_row=data_start_row,
        )
        if role in SHEET_EXPORT_HEADER_ROW_HEIGHTS_PX:
            heights[grid_row_index + 1] = SHEET_EXPORT_HEADER_ROW_HEIGHTS_PX[role] * SHEET_EXPORT_PIXELS_PER_POINT
            continue
        height_px = _sheet_export_data_row_height_px(
            _normalize_sheet_row(raw_row, len(columns)),
            columns=columns,
            document_json=document_json,
        )
        heights[grid_row_index + 1] = height_px * SHEET_EXPORT_PIXELS_PER_POINT
    return heights


def _sheet_export_color(value: Any) -> str | None:
    text = _normalize_sheet_text(value).lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", text):
        return text.upper()
    return None


def _populate_sheet_export_worksheet(
    worksheet: Any,
    table: NoteSheetTableResponse,
    *,
    document_json: dict[str, Any],
    text_columns: set[str] | None = None,
) -> None:
    try:
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="服务端缺少 openpyxl，无法导出 Excel") from exc

    normalized = _normalize_document_json(document_json)
    rows = table.grid_rows or [
        table.columns,
        *[[item.get(column, "") for column in table.columns] for item in table.rows],
    ]
    column_count = len(table.columns)
    safe_sheet_title = re.sub(r"[\\/*?:\[\]]+", "_", _normalize_sheet_text(table.title)).strip() or "表格"
    worksheet.title = safe_sheet_title[:31]
    cell_meta = normalized.get("cell_meta") if isinstance(normalized.get("cell_meta"), dict) else {}
    column_configs = normalized.get("column_configs") if isinstance(normalized.get("column_configs"), dict) else {}

    field_row_index = int(normalized.get("field_row_index") or table.field_row_index or 0)
    data_start_row = _normalize_document_data_start_row(normalized)

    for row_index, row in enumerate(rows, start=1):
        role = _sheet_export_row_role(
            row_index - 1,
            field_row_index=field_row_index,
            data_start_row=data_start_row,
        )
        is_header_row = role in {"group", "field"}
        is_note_row = role == "note"
        normalized_row = _normalize_sheet_row(row, column_count)
        for column_index, value in enumerate(normalized_row, start=1):
            meta = cell_meta.get(f"{row_index - 1}:{column_index - 1}")
            meta = meta if isinstance(meta, dict) else {}
            action = meta.get("action")
            action = action if isinstance(action, dict) else {}
            if _normalize_sheet_text(action.get("type") or action.get("name")) == NOTE_SHEET_CELL_ACTION_SHEET_EXPORT:
                value = ""
            cell = worksheet.cell(row=row_index, column=column_index, value=_normalize_attendance_export_cell(value))
            if text_columns and column_index <= len(table.columns) and table.columns[column_index - 1] in text_columns:
                cell.number_format = "@"
            header = table.columns[column_index - 1] if column_index <= len(table.columns) else ""
            column_config = column_configs.get(header)
            column_config = column_config if isinstance(column_config, dict) else {}
            text_value = _normalize_sheet_text(value)
            link_url = _inline_cell_link_url(value)
            is_link = bool(link_url or text_value.startswith(("http://", "https://")))
            if is_link:
                cell.hyperlink = link_url or text_value
                cell.style = "Hyperlink"

            style = meta.get("style")
            style = style if isinstance(style, dict) else {}
            text_color = _sheet_export_color(style.get("text_color"))
            background_color = _sheet_export_color(style.get("background_color"))
            if background_color is None:
                background_color = _sheet_export_conditional_background(
                    header,
                    text_value,
                )
            cell.font = Font(
                name=_sheet_export_font_name(style.get("font_family")),
                size=_sheet_export_font_size(style.get("font_size"), is_note_row=is_note_row),
                bold=bool(style.get("bold")) or is_header_row,
                italic=bool(style.get("italic")) or None,
                underline="single" if style.get("underline") or is_link else None,
                color=(
                    text_color
                    or (SHEET_EXPORT_LINK_TEXT_COLOR if is_link else None)
                    or (SHEET_EXPORT_NOTE_TEXT_COLOR if is_note_row else None)
                ),
            )
            if background_color:
                cell.fill = PatternFill(fill_type="solid", fgColor=background_color)
            elif is_note_row:
                cell.fill = PatternFill(fill_type="solid", fgColor=SHEET_EXPORT_NOTE_BACKGROUND_COLOR)
            horizontal = _normalize_sheet_text(style.get("text_align"))
            if horizontal not in SHEET_EXPORT_HORIZONTAL_ALIGNMENTS:
                horizontal = "center" if is_header_row or is_note_row else None
            vertical = SHEET_EXPORT_VERTICAL_ALIGNMENTS.get(_normalize_sheet_text(style.get("vertical_align")))
            if vertical is None:
                vertical = "center" if is_header_row or is_note_row else "top"
            cell.alignment = Alignment(
                horizontal=horizontal,
                vertical=vertical,
                wrap_text=_sheet_export_cell_wrap_text(role, column_config),
            )

    for merged in _normalize_sheet_merged_cells(
        normalized.get("merged_cells"),
        row_count=len(rows),
        column_count=column_count,
    ):
        worksheet.merge_cells(
            start_row=merged["row"] + 1,
            start_column=merged["col"] + 1,
            end_row=merged["row"] + merged["rowspan"],
            end_column=merged["col"] + merged["colspan"],
        )

    source_widths = normalized.get("column_widths")
    if isinstance(source_widths, list):
        for column_index, width in enumerate(source_widths[:column_count], start=1):
            if isinstance(width, int | float) and width > 0:
                worksheet.column_dimensions[get_column_letter(column_index)].width = min(max(float(width) / 7, 4), 80)
    for row_number, height in _sheet_export_row_heights(
        rows,
        columns=table.columns,
        document_json=normalized,
    ).items():
        worksheet.row_dimensions[row_number].height = height


def _build_sheet_export_workbook_bytes(
    table: NoteSheetTableResponse,
    *,
    document_json: dict[str, Any],
    text_columns: set[str] | None = None,
) -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="服务端缺少 openpyxl，无法导出 Excel") from exc

    workbook = Workbook()
    _populate_sheet_export_worksheet(
        workbook.active,
        table,
        document_json=document_json,
        text_columns=text_columns,
    )

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _build_workbook_export_bytes(
    sheets: list[tuple[NoteSheetTableResponse, dict[str, Any]]],
) -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise HTTPException(status_code=500, detail="服务端缺少 openpyxl，无法导出 Excel") from exc

    workbook = Workbook()
    default_worksheet = workbook.active
    for index, (table, document_json) in enumerate(sheets):
        worksheet = default_worksheet if index == 0 else workbook.create_sheet()
        _populate_sheet_export_worksheet(
            worksheet,
            table,
            document_json=document_json,
        )

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _sheet_export_filename(workbook: WorkbookDocument | None, document: SheetDocument) -> str:
    """Return the download name for a single-sheet export.

    The default file name is the workbook title when the sheet belongs to one:
    the ``.xlsx`` package is conceptually the workbook, while the sheet name
    stays inside the file as the worksheet tab title.
    """
    workbook_title = _normalize_sheet_text(workbook.title if workbook is not None else "")
    sheet_title = _normalize_sheet_text(document.title)
    base_title = workbook_title or sheet_title or "表格"
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", base_title).strip() or "表格"
    return f"{safe_title}.xlsx"


ATTENDANCE_EXPORT_PHONE_HEADER = "手机号"
ATTENDANCE_EXPORT_PHONE_ANCHOR_HEADER = "昵称"


def _is_attendance_export_sheet(document: SheetDocument) -> bool:
    """考勤表 owns course attendance data, so its export carries its own rules."""
    return (
        _normalize_sheet_text(document.sheet_key) == "attendance"
        or _normalize_sheet_text(document.title) == "考勤表"
    )


def _attendance_export_hidden_headers(columns: list[str], document_json: dict[str, Any]) -> set[str]:
    """Headers the sheet itself hides.

    考勤表 keeps the 促学金 finance fields (视频应返款/已返款/…) hidden: they are
    internal bookkeeping, so the exported file must not carry them either.
    """
    configs = document_json.get("column_configs")
    configs = configs if isinstance(configs, dict) else {}
    hidden: set[str] = set()
    for header in columns:
        config = configs.get(header)
        if isinstance(config, dict) and bool(config.get("hidden")):
            hidden.add(header)
    return hidden


def _attendance_export_column_order(
    columns: list[str],
    document_json: dict[str, Any],
    *,
    with_phone: bool,
) -> tuple[list[int], int | None]:
    """Plan the 考勤表 export columns.

    Returns the source column indexes in export order plus the position of the
    derived 手机号 column. The derived column uses ``-1`` as its placeholder
    index and is inserted directly after 昵称, i.e. at the right edge of 用户信息.
    """
    hidden = _attendance_export_hidden_headers(columns, document_json)
    ordered = [index for index, header in enumerate(columns) if header not in hidden]
    kept_headers = [columns[index] for index in ordered]
    if not with_phone or ATTENDANCE_EXPORT_PHONE_HEADER in kept_headers:
        return ordered, None
    anchor = _get_column_index(kept_headers, ATTENDANCE_EXPORT_PHONE_ANCHOR_HEADER)
    insert_at = anchor + 1 if anchor >= 0 else len(ordered)
    ordered.insert(insert_at, -1)
    return ordered, insert_at


def _attendance_export_column_map(ordered: list[int]) -> dict[int, int]:
    return {old_index: new_index for new_index, old_index in enumerate(ordered) if old_index >= 0}


def _attendance_export_column_runs(
    column_map: dict[int, int],
    start: int,
    span: int,
    *,
    derived_column: int | None = None,
) -> list[tuple[int, int]]:
    """Map one source column range onto consecutive exported column runs.

    ``derived_column`` (the inserted 手机号 column) joins the run that touches it,
    so the 用户信息 group keeps covering its new rightmost field.
    """
    mapped = sorted(column_map[index] for index in range(start, start + span) if index in column_map)
    runs: list[tuple[int, int]] = []
    for new_index in mapped:
        if runs and new_index == runs[-1][0] + runs[-1][1]:
            runs[-1] = (runs[-1][0], runs[-1][1] + 1)
        else:
            runs.append((new_index, 1))
    if derived_column is not None:
        for position, (run_start, run_span) in enumerate(runs):
            if run_start + run_span == derived_column:
                runs[position] = (run_start, run_span + 1)
    return runs


def _attendance_export_cell_coordinates(key: Any) -> tuple[int, int] | None:
    row_text, separator, column_text = str(key).partition(":")
    if not separator:
        return None
    try:
        return int(row_text), int(column_text)
    except ValueError:
        return None


def _attendance_export_insert_group_cell(cells: list[dict[str, Any]], position: int) -> None:
    """Insert the derived 手机号 column into a header-group row as an empty cell.

    ``header_groups`` is a per-column label row (the visual span lives in
    ``merged_cells``), so the new column only needs its own empty label cell.
    """
    cursor = 0
    for index, cell in enumerate(cells):
        try:
            span = max(int(cell.get("colspan") or 1), 1)
        except (TypeError, ValueError):
            span = 1
        if cursor + span == position:
            cells.insert(index + 1, {"label": "", "colspan": 1})
            return
        if cursor < position < cursor + span:
            leading = position - cursor
            cells[index] = {**cell, "colspan": leading}
            cells.insert(index + 1, {"label": "", "colspan": 1})
            trailing = span - leading - 1
            if trailing > 0:
                cells.insert(index + 2, {**cell, "label": "", "colspan": trailing})
            return
        cursor += span
    cells.append({"label": "", "colspan": 1})


def _attendance_export_grid_rows(
    grid_rows: list[Any],
    *,
    columns: list[str],
    ordered: list[int],
    phone_map: dict[str, str] | None,
    field_row_index: int,
    data_start_index: int,
) -> list[list[Any]]:
    """Rebuild rows for the 考勤表 export order and fill the derived 手机号 column."""
    student_index = _get_column_index(columns, "学号")

    def phone_value(row: list[Any]) -> str:
        if phone_map is None or student_index < 0:
            return ""
        student_id = _normalize_sheet_text(_extract_cell_value(row[student_index]))
        return phone_map.get(student_id, "")

    next_rows: list[list[Any]] = []
    for row_index, raw_row in enumerate(grid_rows):
        row = _normalize_sheet_row(raw_row, len(columns))
        if row_index == field_row_index:
            derived: Any = ATTENDANCE_EXPORT_PHONE_HEADER
        elif row_index >= data_start_index:
            derived = phone_value(row)
        else:
            derived = ""
        next_rows.append([derived if old_index < 0 else row[old_index] for old_index in ordered])
    return next_rows


def _customize_attendance_export(
    table: NoteSheetTableResponse,
    document_json: dict[str, Any],
    *,
    phone_map: dict[str, str] | None = None,
) -> tuple[NoteSheetTableResponse, dict[str, Any]]:
    """Inherit the generic sheet export and apply the 考勤表-specific rules.

    A 考勤表 export differs from a generic sheet export in two ways:

    - columns the sheet hides (its 促学金 finance fields) are dropped;
    - a ``手机号`` column joins the right edge of 用户信息, filled from the
      workbook 报名表 by 学号.

    ``phone_map`` is ``None`` when the caller may not read the 报名表; the export
    then keeps the sheet columns untouched instead of leaking phone numbers.
    """
    columns = list(table.columns)
    if not columns:
        return table, document_json

    ordered, phone_index = _attendance_export_column_order(
        columns,
        document_json,
        with_phone=phone_map is not None,
    )
    next_columns = [
        ATTENDANCE_EXPORT_PHONE_HEADER if old_index < 0 else columns[old_index]
        for old_index in ordered
    ]
    if next_columns == columns:
        return table, document_json

    column_map = _attendance_export_column_map(ordered)
    field_row_index = int(document_json.get("field_row_index") or table.field_row_index or 0)
    # ``data_start_row`` is a zero-based grid index; the note row sits just above it.
    data_start_index = _normalize_document_data_start_row(document_json)
    source_grid = table.grid_rows or [
        columns,
        *[[item.get(header, "") for header in columns] for item in table.rows],
    ]
    grid_rows = _attendance_export_grid_rows(
        source_grid,
        columns=columns,
        ordered=ordered,
        phone_map=phone_map,
        field_row_index=field_row_index,
        data_start_index=data_start_index,
    )
    next_document = dict(document_json)
    next_document["columns"] = next_columns
    next_document["grid_rows"] = grid_rows

    source_rows = document_json.get("rows")
    if isinstance(source_rows, list):
        next_document["rows"] = _attendance_export_grid_rows(
            source_rows,
            columns=columns,
            ordered=ordered,
            phone_map=phone_map,
            field_row_index=-1,
            data_start_index=0,
        )

    anchor_index = _get_column_index(columns, ATTENDANCE_EXPORT_PHONE_ANCHOR_HEADER)
    row_count = max(len(grid_rows), 1)

    source_ids = document_json.get("column_ids")
    if isinstance(source_ids, list) and len(source_ids) == len(columns):
        anchor_id = source_ids[anchor_index] if 0 <= anchor_index < len(source_ids) else ""
        next_ids: list[Any] = []
        for old_index in ordered:
            if old_index >= 0:
                next_ids.append(source_ids[old_index])
            elif anchor_id:
                next_ids.append(f"{anchor_id}_phone")
            else:
                next_ids.append(_new_sheet_column_id())
        next_document["column_ids"] = next_ids

    source_widths = document_json.get("column_widths")
    if isinstance(source_widths, list):
        anchor_width = source_widths[anchor_index] if 0 <= anchor_index < len(source_widths) else None
        next_widths: list[Any] = []
        for old_index in ordered:
            if old_index < 0:
                next_widths.append(anchor_width or 118)
            else:
                next_widths.append(source_widths[old_index] if old_index < len(source_widths) else None)
        next_document["column_widths"] = next_widths

    source_configs = document_json.get("column_configs")
    if isinstance(source_configs, dict) and source_configs:
        next_configs: dict[str, Any] = {}
        for old_index, new_index in column_map.items():
            config = source_configs.get(columns[old_index])
            next_configs[next_columns[new_index]] = deepcopy(config) if isinstance(config, dict) else {}
        if phone_index is not None:
            anchor_config = source_configs.get(columns[anchor_index]) if anchor_index >= 0 else None
            phone_config = deepcopy(anchor_config) if isinstance(anchor_config, dict) else {}
            phone_config.pop("hidden", None)
            next_configs[ATTENDANCE_EXPORT_PHONE_HEADER] = phone_config
        next_document["column_configs"] = next_configs

    source_meta = document_json.get("cell_meta")
    if isinstance(source_meta, dict):
        next_meta: dict[str, Any] = {}
        anchor_meta_by_row: dict[int, Any] = {}
        for key, value in source_meta.items():
            coordinates = _attendance_export_cell_coordinates(key)
            if coordinates is None:
                continue
            source_row, source_column = coordinates
            if source_column == anchor_index:
                anchor_meta_by_row[source_row] = value
            if source_column in column_map:
                next_meta[f"{source_row}:{column_map[source_column]}"] = value
        if phone_index is not None:
            for source_row, value in anchor_meta_by_row.items():
                next_meta.setdefault(f"{source_row}:{phone_index}", deepcopy(value))
        next_document["cell_meta"] = next_meta

    source_merged = document_json.get("merged_cells")
    if isinstance(source_merged, list):
        next_merged: list[dict[str, Any]] = []
        for item in source_merged:
            merged = _normalize_sheet_merged_cell(item, row_count=row_count, column_count=len(columns))
            if merged is None:
                continue
            for new_column, new_span in _attendance_export_column_runs(
                column_map,
                merged["col"],
                merged["colspan"],
                derived_column=phone_index,
            ):
                next_merged.append({
                    "row": merged["row"],
                    "col": new_column,
                    "rowspan": merged["rowspan"],
                    "colspan": new_span,
                })
        next_document["merged_cells"] = next_merged

    source_groups = document_json.get("header_groups")
    if isinstance(source_groups, list):
        next_groups: list[list[dict[str, Any]]] = []
        for group_row in source_groups:
            if not isinstance(group_row, list):
                continue
            cursor = 0
            next_group_row: list[dict[str, Any]] = []
            for cell in group_row:
                if not isinstance(cell, dict):
                    cursor += 1
                    continue
                try:
                    span = max(int(cell.get("colspan") or 1), 1)
                except (TypeError, ValueError):
                    span = 1
                for position, (_new_column, new_span) in enumerate(
                    _attendance_export_column_runs(column_map, cursor, span)
                ):
                    next_group_row.append({
                        **cell,
                        "label": cell.get("label") if position == 0 else "",
                        "colspan": new_span,
                    })
                cursor += span
            if phone_index is not None:
                _attendance_export_insert_group_cell(next_group_row, phone_index)
            next_groups.append(next_group_row)
        next_document["header_groups"] = next_groups

    data_rows = _attendance_export_grid_rows(
        [[item.get(header, "") for header in columns] for item in table.rows],
        columns=columns,
        ordered=ordered,
        phone_map=phone_map,
        field_row_index=-1,
        data_start_index=0,
    )
    next_table = table.model_copy(update={
        "columns": next_columns,
        "rows": [dict(zip(next_columns, row)) for row in data_rows],
        "grid_rows": grid_rows,
    })
    return next_table, next_document


def _resolve_attendance_export_phone_map(
    session: Session,
    current_user: User | None,
    workbook: WorkbookDocument | None,
) -> dict[str, str] | None:
    """Read 手机号 from the workbook 报名表, but only for callers allowed to read it."""
    if workbook is None:
        return None
    registration_document = _get_workbook_sheet_by_key_or_title(
        session,
        workbook,
        sheet_key="registration",
        title="报名表",
    )
    if registration_document is None:
        return None
    registration_access = _resolve_sheet_resource_access(
        session,
        registration_document,
        current_user,
        workbook=workbook,
    )
    if not registration_access.capabilities.can_read:
        return None
    return _build_registration_phone_map(registration_document)


def _workbook_export_filename(workbook: WorkbookDocument) -> str:
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", _normalize_sheet_text(workbook.title)).strip() or "工作簿"
    return f"{safe_title}.xlsx"


def _ensure_table_data_row(rows: list[Any], row_index: int, columns: list[str]) -> None:
    while len(rows) <= row_index:
        rows.append([""] * len(columns))


def _set_table_data_cell(
    rows: list[Any],
    *,
    row_index: int,
    column_index: int,
    value: Any,
    columns: list[str],
) -> bool:
    if row_index < 0:
        raise HTTPException(status_code=400, detail="数据行号超出表格范围")
    _ensure_table_data_row(rows, row_index, columns)
    current_value = _extract_row_cell_value(rows[row_index], column_index, columns)
    if current_value == value:
        return False
    rows[row_index] = _set_row_cell_value(rows[row_index], columns, column_index, value)
    return True


def _ensure_table_grid_row(grid_rows: list[Any], row_index: int, column_count: int) -> None:
    while len(grid_rows) <= row_index:
        grid_rows.append([""] * column_count)


def _set_table_grid_cell(
    grid_rows: list[Any],
    *,
    grid_row_index: int,
    column_index: int,
    value: Any,
    column_count: int,
) -> bool:
    if grid_row_index < 0:
        raise HTTPException(status_code=400, detail="表格行号超出范围")
    _ensure_table_grid_row(grid_rows, grid_row_index, column_count)
    current_cells = _normalize_sheet_row(grid_rows[grid_row_index], column_count)
    current_value = current_cells[column_index] if column_index < len(current_cells) else ""
    if current_value == value:
        return False
    current_cells[column_index] = value
    grid_rows[grid_row_index] = current_cells
    return True


def _set_table_sheet_cell(
    rows: list[Any],
    grid_rows: list[Any],
    *,
    sheet_row: int,
    column_index: int,
    value: Any,
    columns: list[str],
    data_start_row: int,
) -> tuple[bool, bool]:
    if sheet_row <= 0:
        raise HTTPException(status_code=400, detail="sheet_row 必须从 1 开始")
    if column_index < 0 or column_index >= len(columns):
        raise HTTPException(status_code=400, detail="列号超出表格范围")
    if sheet_row <= data_start_row:
        changed = _set_table_grid_cell(
            grid_rows,
            grid_row_index=sheet_row - 1,
            column_index=column_index,
            value=value,
            column_count=len(columns),
        )
        return changed, False
    changed = _set_table_data_cell(
        rows,
        row_index=_table_sheet_row_to_data_index(sheet_row, data_start_row),
        column_index=column_index,
        value=value,
        columns=columns,
    )
    return changed, True


def _resolve_table_operation_column(columns: list[str], operation: NoteSheetTablePatchOperation) -> int:
    column = operation.column if operation.column is not None else operation.field
    column_index = _find_table_column_index(columns, column)
    if column_index is None:
        raise HTTPException(status_code=400, detail=f"找不到字段列: {column}")
    return column_index


def _apply_table_write_fields_operation(
    rows: list[Any],
    *,
    columns: list[str],
    data_start_row: int,
    operation: NoteSheetTablePatchOperation,
) -> tuple[int, set[int]]:
    if not operation.rows:
        return 0, set()

    writable_fields = [
        field
        for field in (operation.fields or sorted({
            str(key)
            for item in operation.rows
            for key in item
            if not str(key).startswith("_") and str(key) != operation.key_field
        }))
        if not str(field).startswith("_")
    ]
    column_indexes: dict[str, int] = {}
    for field in writable_fields:
        index = _find_table_column_index(columns, field)
        if index is None:
            raise HTTPException(status_code=400, detail=f"找不到字段列: {field}")
        column_indexes[field] = index

    key_row_map: dict[str, int] = {}
    if operation.key_field:
        key_column_index = _find_table_column_index(columns, operation.key_field)
        if key_column_index is None:
            raise HTTPException(status_code=400, detail=f"找不到 key_field 字段列: {operation.key_field}")
        for row_index, row in enumerate(rows):
            key = _normalize_sheet_text(_extract_row_cell_value(row, key_column_index, columns))
            if key and key not in key_row_map:
                key_row_map[key] = row_index

    if operation.start_row_index is not None:
        current_row_index = operation.start_row_index
    elif operation.start_sheet_row is not None:
        current_row_index = _table_sheet_row_to_data_index(operation.start_sheet_row, data_start_row)
    else:
        current_row_index = 0

    updated_cells = 0
    updated_rows: set[int] = set()
    for offset, incoming in enumerate(operation.rows):
        target_row_index: int | None = None
        if operation.key_field:
            key_value = _normalize_sheet_text(incoming.get(operation.key_field))
            target_row_index = key_row_map.get(key_value)
            if target_row_index is None and operation.append_missing:
                target_row_index = len(rows)
                key_row_map[key_value] = target_row_index
                # An appended row must carry its key, or the next upsert duplicates it.
                if key_value and _set_table_data_cell(
                    rows,
                    row_index=target_row_index,
                    column_index=key_column_index,
                    value=incoming.get(operation.key_field),
                    columns=columns,
                ):
                    updated_cells += 1
                    updated_rows.add(target_row_index)
        else:
            target_row_index = current_row_index + offset

        if target_row_index is None or target_row_index < 0:
            continue

        for field, column_index in column_indexes.items():
            if field not in incoming:
                continue
            if _set_table_data_cell(
                rows,
                row_index=target_row_index,
                column_index=column_index,
                value=incoming.get(field),
                columns=columns,
            ):
                updated_cells += 1
                updated_rows.add(target_row_index)

    return updated_cells, updated_rows


def _apply_table_write_range_operation(
    rows: list[Any],
    grid_rows: list[Any],
    *,
    columns: list[str],
    data_start_row: int,
    operation: NoteSheetTablePatchOperation,
) -> tuple[int, set[int]]:
    if operation.cell:
        start_sheet_row, start_column_index = _parse_table_cell_reference(operation.cell)
    else:
        start_column_index = _resolve_table_operation_column(columns, operation)
        if operation.start_sheet_row is not None:
            start_sheet_row = operation.start_sheet_row
        elif operation.start_row_index is not None:
            start_sheet_row = _table_data_index_to_sheet_row(operation.start_row_index, data_start_row)
        else:
            start_sheet_row = _table_data_index_to_sheet_row(0, data_start_row)

    updated_cells = 0
    updated_rows: set[int] = set()
    for row_offset, row_values in enumerate(operation.values):
        for column_offset, value in enumerate(row_values):
            column_index = start_column_index + column_offset
            if column_index < 0 or column_index >= len(columns):
                continue
            changed, is_data_row = _set_table_sheet_cell(
                rows,
                grid_rows,
                sheet_row=start_sheet_row + row_offset,
                column_index=column_index,
                value=value,
                columns=columns,
                data_start_row=data_start_row,
            )
            if changed:
                updated_cells += 1
                if is_data_row:
                    updated_rows.add(_table_sheet_row_to_data_index(start_sheet_row + row_offset, data_start_row))
    return updated_cells, updated_rows


def _apply_table_set_cell_operation(
    rows: list[Any],
    grid_rows: list[Any],
    *,
    columns: list[str],
    data_start_row: int,
    operation: NoteSheetTablePatchOperation,
) -> tuple[int, set[int]]:
    if operation.cell:
        sheet_row, column_index = _parse_table_cell_reference(operation.cell)
    else:
        column_index = _resolve_table_operation_column(columns, operation)
        if operation.sheet_row is not None:
            sheet_row = operation.sheet_row
        elif operation.row_index is not None:
            sheet_row = _table_data_index_to_sheet_row(operation.row_index, data_start_row)
        else:
            raise HTTPException(status_code=400, detail="set_cell 需要 cell、sheet_row 或 row_index")

    changed, is_data_row = _set_table_sheet_cell(
        rows,
        grid_rows,
        sheet_row=sheet_row,
        column_index=column_index,
        value=operation.value,
        columns=columns,
        data_start_row=data_start_row,
    )
    if not changed:
        return 0, set()
    return 1, {_table_sheet_row_to_data_index(sheet_row, data_start_row)} if is_data_row else set()


def _apply_table_set_note_cell_operation(
    grid_rows: list[Any],
    *,
    columns: list[str],
    field_row_index: int,
    operation: NoteSheetTablePatchOperation,
) -> int:
    column_index = _resolve_table_operation_column(columns, operation)
    if operation.sheet_row is not None:
        grid_row_index = operation.sheet_row - 1
    elif operation.row_index is not None:
        grid_row_index = operation.row_index
    else:
        grid_row_index = field_row_index + 1
    return int(_set_table_grid_cell(
        grid_rows,
        grid_row_index=grid_row_index,
        column_index=column_index,
        value=operation.value,
        column_count=len(columns),
    ))


def _apply_note_sheet_table_patch(
    document_json: dict[str, Any],
    operations: list[NoteSheetTablePatchOperation],
) -> tuple[dict[str, Any], int, int]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = list(_extract_document_rows(normalized))
    data_start_row = _normalize_document_data_start_row(normalized)
    field_row_index = int(normalized.get("field_row_index") or 0)
    raw_grid_rows = _extract_document_grid_rows(normalized)
    grid_rows = [
        _normalize_sheet_row(row, len(columns))
        for row in raw_grid_rows[:data_start_row]
    ]
    if not grid_rows and data_start_row:
        grid_rows = [[""] * len(columns) for _ in range(data_start_row)]

    updated_cells = 0
    updated_rows: set[int] = set()
    for operation in operations:
        if operation.type == "write_fields":
            cell_count, row_indexes = _apply_table_write_fields_operation(
                rows,
                columns=columns,
                data_start_row=data_start_row,
                operation=operation,
            )
        elif operation.type == "write_range":
            cell_count, row_indexes = _apply_table_write_range_operation(
                rows,
                grid_rows,
                columns=columns,
                data_start_row=data_start_row,
                operation=operation,
            )
        elif operation.type == "set_cell":
            cell_count, row_indexes = _apply_table_set_cell_operation(
                rows,
                grid_rows,
                columns=columns,
                data_start_row=data_start_row,
                operation=operation,
            )
        elif operation.type == "set_note_cell":
            cell_count = _apply_table_set_note_cell_operation(
                grid_rows,
                columns=columns,
                field_row_index=field_row_index,
                operation=operation,
            )
            row_indexes = set()
        else:  # pragma: no cover - guarded by pydantic Literal
            raise HTTPException(status_code=400, detail=f"未知表格操作: {operation.type}")
        updated_cells += cell_count
        updated_rows.update(row_indexes)

    next_document = {
        **normalized,
        "columns": columns,
        "grid_rows": [*grid_rows, *rows] if grid_rows else raw_grid_rows,
    }
    return _replace_document_data_rows(next_document, rows), updated_cells, len(updated_rows)


def _serialize_workbook_summary(
    workbook: WorkbookDocument,
    *,
    sheet_count: int = 0,
    access: NoteSheetResourceAccess | None = None,
) -> dict[str, Any]:
    return {
        "id": _require_workbook_numeric_id(workbook),
        "title": workbook.title,
        "owner_user_id": workbook.owner_user_id,
        "created_by_user_id": workbook.created_by_user_id,
        "updated_by_user_id": workbook.updated_by_user_id,
        "created_at": float(workbook.created_at or 0.0),
        "updated_at": float(workbook.updated_at or 0.0),
        "deleted_at": workbook.deleted_at,
        "deleted_by_user_id": workbook.deleted_by_user_id,
        "sheet_count": sheet_count,
        "access": access,
    }


def _independent_workbook_defined_names(workbook_id: int) -> list[dict[str, Any]] | None:
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import AttendanceStorageError, LocalAttendanceSheetClient

    try:
        return list(LocalAttendanceSheetClient().get_workbook_document(workbook_id).get("defined_names") or [])
    except AttendanceStorageError:
        return None


def _serialize_workbook_detail(
    session: Session,
    workbook: WorkbookDocument,
    *,
    current_user: User | None = None,
    access: NoteSheetResourceAccess | None = None,
    timings: list[tuple[str, float]] | None = None,
) -> dict[str, Any]:
    checkpoint = time.perf_counter()
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "workbook_links")
    sheet_ids = [link.sheet_id for link in links]
    sheet_map = _load_sheet_summaries_by_refs(session, sheet_ids)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "sheet_summaries")
    sheets = list({str(sheet.id): sheet for sheet in sheet_map.values()}.values())
    sheet_workbook_refs = _list_workbook_refs_for_sheet_ids(
        session,
        sheet_ids,
        current_user,
        sheet_map=sheet_map,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "sheet_workbook_refs")
    parent_workbook_id = _require_workbook_numeric_id(workbook)
    ordered_sheets: list[dict[str, Any]] = []
    for link in links:
        sheet = sheet_map.get(str(link.sheet_id))
        if sheet is None:
            continue
        sheet_access = _resolve_sheet_resource_access(
            session,
            sheet,
            current_user,
            workbook=workbook,
            workbook_access=access,
        )
        if not sheet_access.capabilities.can_read:
            continue
        ordered_sheets.append(_serialize_sheet_summary(
            sheet,
            workbook_items=sheet_workbook_refs.get(str(sheet.id), []),
            parent_workbook_id=parent_workbook_id,
            access=sheet_access,
        ))
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "sheet_access")
    defined_names = _get_workbook_defined_names(session, workbook)
    if any(_normalize_sheet_text(sheet.owner_type) == "course_workbook" for sheet in sheets):
        # Attendance course names live in the attendance runtime; the CodeYun
        # shell copy is frozen at activation and must not be projected.
        independent_names = _independent_workbook_defined_names(parent_workbook_id)
        if independent_names is not None:
            defined_names = independent_names
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "defined_names")
    return {
        **_serialize_workbook_summary(workbook, sheet_count=len(ordered_sheets), access=access),
        "sheets": ordered_sheets,
        "defined_names": defined_names,
    }


def _serialize_resource_access_grants(
    session: Session,
    *,
    resource_type: str,
    resource_id: str,
) -> list[NoteSheetResourceAccessGrantItem]:
    grants = _fetch_resource_grants(session, resource_type, resource_id)
    user_ids = sorted({
        int(grant.subject_user_id)
        for grant in grants
        if grant.subject_user_id is not None
    })
    users = session.exec(select(User).where(User.id.in_(user_ids))).all() if user_ids else []
    user_map = {user.id: user for user in users}

    result: list[NoteSheetResourceAccessGrantItem] = []
    for grant in sorted(grants, key=lambda item: (item.subject_type, item.subject_key)):
        role = _normalize_resource_role(grant.role)
        if role is None:
            continue
        user = user_map.get(grant.subject_user_id) if grant.subject_user_id is not None else None
        result.append(NoteSheetResourceAccessGrantItem(
            subject_type=grant.subject_type,  # type: ignore[arg-type]
            subject_key=grant.subject_key,
            subject_user_id=grant.subject_user_id,
            username=user.username if user is not None else "",
            nickname=user.nickname if user is not None else "",
            role=role,
        ))
    return result


def _resolve_resource_access_update_subject(
    session: Session,
    item: NoteSheetResourceAccessGrantUpdate,
) -> tuple[str, str, int | None]:
    if item.subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS:
        return RESOURCE_ACCESS_SUBJECT_ANONYMOUS, RESOURCE_ACCESS_SUBJECT_ANONYMOUS, None

    user: User | None = None
    if item.subject_user_id is not None:
        user = session.get(User, item.subject_user_id)
    if user is None and item.username:
        user = session.exec(select(User).where(User.username == item.username.strip())).first()
    if user is None:
        raise HTTPException(status_code=400, detail="用户不存在")
    return RESOURCE_ACCESS_SUBJECT_USER, _build_resource_subject_key(RESOURCE_ACCESS_SUBJECT_USER, user.id), user.id


def _save_resource_access_grants(
    session: Session,
    *,
    resource_type: str,
    resource_id: str,
    payload: NoteSheetResourceAccessUpdateRequest,
    current_user: User,
) -> None:
    now = time.time()
    existing = {
        grant.subject_key: grant
        for grant in _fetch_resource_grants(session, resource_type, resource_id)
    }
    desired_subject_keys: set[str] = set()
    normalized_items: dict[str, tuple[str, int | None, str]] = {}

    for item in payload.grants:
        subject_type, subject_key, subject_user_id = _resolve_resource_access_update_subject(session, item)
        desired_subject_keys.add(subject_key)
        if item.role == "none":
            continue
        role = _normalize_resource_role(item.role)
        if role is None:
            raise HTTPException(status_code=400, detail="非法权限角色")
        if subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS and role in {"editor", "manager"}:
            raise HTTPException(status_code=400, detail="游客不能拥有编辑权限")
        normalized_items[subject_key] = (subject_type, subject_user_id, role)

    for subject_key, grant in list(existing.items()):
        if subject_key not in normalized_items:
            session.delete(grant)

    for subject_key, (subject_type, subject_user_id, role) in normalized_items.items():
        grant = existing.get(subject_key)
        if grant is None:
            grant = ResourceAccessGrant(
                resource_type=resource_type,
                resource_id=resource_id,
                subject_key=subject_key,
                subject_type=subject_type,
                subject_user_id=subject_user_id,
                role=role,
                created_at=now,
                updated_at=now,
                updated_by_user_id=current_user.id,
            )
        else:
            grant.subject_type = subject_type
            grant.subject_user_id = subject_user_id
            grant.role = role
            grant.updated_at = now
            grant.updated_by_user_id = current_user.id
        session.add(grant)


def _build_resource_access_response(
    session: Session,
    *,
    resource_type: Literal["workbook", "sheet"],
    numeric_id: int,
    resource_id: str,
    access: NoteSheetResourceAccess,
) -> NoteSheetResourceAccessResponse:
    return NoteSheetResourceAccessResponse(
        resource_type=resource_type,
        resource_id=numeric_id,
        access=access,
        grants=_serialize_resource_access_grants(session, resource_type=resource_type, resource_id=resource_id),
    )


def _get_next_workbook_link_order(session: Session, workbook_id: str) -> int:
    workbook_map = load_workbooks_by_refs(session, [workbook_id])
    workbook_refs = {
        ref
        for workbook in {str(workbook.id): workbook for workbook in workbook_map.values()}.values()
        for ref in workbook_ref_aliases(workbook)
    } or {str(workbook_id)}
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_refs))
        .order_by(WorkbookSheetLink.order_index.desc(), WorkbookSheetLink.created_at.desc())
    ).all()
    if not links:
        return 10
    return max(int(links[0].order_index or 0), 0) + 10


@router.get("/access-users", response_model=NoteSheetAccessUserOptionsResponse)
def list_note_sheet_access_users(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    query_text = q.strip()
    statement = select(User).where(User.is_active == True)  # noqa: E712
    if query_text:
        pattern = f"%{query_text}%"
        statement = statement.where(or_(User.username.like(pattern), User.nickname.like(pattern)))
    statement = statement.order_by(User.username.asc(), User.id.asc()).limit(limit)

    users = session.exec(statement).all()
    return NoteSheetAccessUserOptionsResponse(
        users=[
            NoteSheetAccessUserOption(
                id=user.id or 0,
                username=user.username,
                nickname=user.nickname or "",
            )
            for user in users
            if user.id is not None
        ],
    )


@router.get("/sheets", response_model=list[NoteSheetSummaryResponse])
def list_note_sheets(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    documents = session.exec(
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(SheetDocument.owner_user_id == current_user.id)
        .where(_active_sheet_condition())
        .order_by(SheetDocument.updated_at.desc(), SheetDocument.created_at.desc())
    ).all()
    workbook_refs = _list_workbook_refs_for_sheet_ids(session, [document.id for document in documents], current_user)
    parent_workbook_ids = _list_parent_workbook_ids_for_sheet_ids(session, [document.id for document in documents])
    return [
        NoteSheetSummaryResponse.model_validate(
            _serialize_sheet_summary(
                document,
                workbook_items=workbook_refs.get(document.id, []),
                parent_workbook_id=parent_workbook_ids.get(str(document.id)),
                access=_resolve_sheet_resource_access(session, document, current_user),
            ),
        )
        for document in documents
    ]


@router.get("/trash", response_model=NoteSheetTrashResponse)
def list_note_sheet_trash(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    sheet_query = (
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(_deleted_sheet_condition())
        .order_by(SheetDocument.deleted_at.desc(), SheetDocument.updated_at.desc())
    )
    workbook_query = (
        select(WorkbookDocument)
        .where(_deleted_workbook_condition())
        .order_by(WorkbookDocument.deleted_at.desc(), WorkbookDocument.updated_at.desc())
    )
    if not current_user.is_superuser:
        sheet_query = sheet_query.where(SheetDocument.owner_user_id == current_user.id)
        workbook_query = workbook_query.where(WorkbookDocument.owner_user_id == current_user.id)

    sheets = session.exec(sheet_query).all()
    workbooks = session.exec(workbook_query).all()
    sheet_ids = [sheet.id for sheet in sheets]
    workbook_items = _list_workbook_refs_for_sheet_ids(
        session,
        sheet_ids,
        current_user,
        include_deleted=True,
    )
    parent_workbook_ids = _list_parent_workbook_ids_for_sheet_ids(
        session,
        sheet_ids,
        include_deleted=True,
    )

    workbook_refs = [ref for workbook in workbooks for ref in workbook_ref_aliases(workbook)]
    links = session.exec(
        select(WorkbookSheetLink).where(WorkbookSheetLink.workbook_id.in_(workbook_refs))
    ).all() if workbook_refs else []
    linked_sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links], include_deleted=True)
    workbook_ref_map = {
        ref: workbook
        for workbook in workbooks
        for ref in workbook_ref_aliases(workbook)
    }
    workbook_sheet_counts: dict[str, int] = {}
    for link in links:
        workbook = workbook_ref_map.get(str(link.workbook_id))
        if workbook is None or linked_sheet_map.get(str(link.sheet_id)) is None:
            continue
        workbook_key = str(workbook.id)
        workbook_sheet_counts[workbook_key] = workbook_sheet_counts.get(workbook_key, 0) + 1

    return NoteSheetTrashResponse(
        sheets=[
            NoteSheetSummaryResponse.model_validate(
                _serialize_sheet_summary(
                    sheet,
                    workbook_items=workbook_items.get(str(sheet.id), []),
                    parent_workbook_id=parent_workbook_ids.get(str(sheet.id)),
                    access=_resolve_sheet_resource_access(session, sheet, current_user),
                ),
            )
            for sheet in sheets
        ],
        workbooks=[
            WorkbookSummaryResponse.model_validate(
                _serialize_workbook_summary(
                    workbook,
                    sheet_count=workbook_sheet_counts.get(str(workbook.id), 0),
                    access=_resolve_workbook_resource_access(session, workbook, current_user),
                ),
            )
            for workbook in workbooks
        ],
    )


@router.post("/perf-logs", response_model=NoteSheetPerfLogResponse)
def append_note_sheet_perf_logs(
    payload: NoteSheetPerfLogRequest,
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    return _write_note_sheet_perf_log_batch(payload, current_user)


@router.post("/sheets", response_model=NoteSheetDetailResponse)
def create_note_sheet(
    payload: NoteSheetCreateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook: WorkbookDocument | None = None
    if payload.workbook_id is not None:
        workbook, _workbook_access = _get_workbook_or_404(
            session,
            current_user,
            payload.workbook_id,
            required_role="editor",
        )

    now = time.time()
    document_identity = allocate_new_sheet_identity(session)
    document = SheetDocument(
        id=document_identity.primary_id,
        numeric_id=document_identity.numeric_id,
        legacy_id=document_identity.legacy_id,
        scope="notes",
        owner_type="user",
        owner_key=str(current_user.id),
        sheet_key="pending",
        title=_normalize_title(payload.title, default_value="未命名表格"),
        engine="handsontable",
        document_json=_strip_formula_cell_rich_text(_normalize_created_document_json(payload.document_json)),
        version=1,
        owner_user_id=current_user.id,
        created_by_user_id=current_user.id,
        updated_by_user_id=current_user.id,
        created_at=now,
        updated_at=now,
    )
    session.add(document)
    session.flush()
    document.sheet_key = str(_require_sheet_numeric_id(document))
    session.add(document)
    if workbook is not None:
        workbook_ref = _workbook_link_ref(workbook)
        sheet_ref = _sheet_link_ref(document)
        session.add(
            WorkbookSheetLink(
                workbook_id=workbook_ref,
                sheet_id=sheet_ref,
                order_index=_get_next_workbook_link_order(session, workbook_ref),
                created_at=now,
            ),
        )
        workbook.updated_by_user_id = current_user.id
        workbook.updated_at = now
        session.add(workbook)
    session.commit()
    session.refresh(document)
    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            access=_resolve_sheet_resource_access(session, document, current_user, workbook=workbook),
        ),
    )


def _build_independent_attendance_detail_payload(
    session: Session,
    document: SheetDocument,
    source: dict[str, Any],
    *,
    access: NoteSheetResourceAccess,
    workbook: WorkbookDocument | None,
    current_user: User | None,
    page: int = 1,
    page_size: int | None = None,
    paginate: bool | None = None,
    include_workbook_context: bool = True,
    column_filters: dict[str, Any] | None = None,
    row_filter_programs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Serialize local attendance data without touching CodeYun sheet storage."""
    workbook_items, parent_workbook_id = _get_sheet_workbook_context(
        session,
        document,
        current_user,
        workbook=workbook,
        include_workbook_context=include_workbook_context,
    )
    full_document = _normalize_document_json(dict(source["document_json"]))
    full_document, header_link_count = _apply_course_attendance_header_links_for_response(
        session,
        document,
        full_document,
    )
    if header_link_count:
        full_document = _normalize_document_json(full_document)

    document_paginate_enabled, document_page_size = _get_normalized_document_pagination_settings(full_document)
    effective_paginate = document_paginate_enabled if paginate is None else paginate
    if effective_paginate:
        if column_filters or row_filter_programs:
            page_document, pagination = _build_filtered_paged_document(
                full_document,
                page=page,
                page_size=page_size if page_size is not None else document_page_size,
                column_filters=column_filters or {},
                row_filter_programs=row_filter_programs or [],
                assume_normalized=True,
            )
        else:
            page_document, pagination = _build_paged_document(
                full_document,
                page=page,
                page_size=page_size if page_size is not None else document_page_size,
                assume_normalized=True,
            )
    else:
        page_document = full_document
        pagination = None

    result = _serialize_sheet_detail(
        document,
        workbook_items=workbook_items,
        parent_workbook_id=parent_workbook_id,
        document_json=page_document,
        pagination=pagination,
        access=access,
        defined_names_context=source.get("defined_names_context"),
    )
    # Workbook/access lookups use CodeYun's metadata session and may refresh
    # the legacy shell row in SQLAlchemy's identity map. Restore authoritative
    # attendance metadata in the serialized response instead of leaking the
    # legacy copy's version/title/timestamp.
    result["title"] = source["title"]
    result["engine"] = source["engine"]
    result["version"] = source["version"]
    result["updated_at"] = source["updated_at"]
    return result


def _persist_attendance_summary_mutation(
    session: Session,
    document: SheetDocument,
    independent_source: dict[str, Any] | None,
    next_document: dict[str, Any],
    *,
    sheet_id: int,
    workbook_id: int | None,
    current_user: User | None,
) -> dict[str, Any]:
    """把考勤汇总表的改动写回真正拥有这张表的数据源。

    考勤汇总表的权威数据在考勤库，CodeYun 侧的行只是历史外壳。判定必须只留
    一处：一旦 ``_bind_independent_attendance_document`` 绑定成功，就只能写回
    考勤库；写外壳会让改动落进一份页面根本不读的旧副本，版本号也会和前端看到
    的版本错开。
    """

    if independent_source is None:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id if current_user is not None else None
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)
        return _normalize_document_json(dict(document.document_json or {}))

    # 先结束 CodeYun 侧事务，避免两侧数据库写锁互相等待。
    session.commit()
    result = _replace_independent_attendance_summary_document(
        document,
        independent_source,
        next_document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    return _normalize_document_json(dict(result.get("document_json") or {}))


def _patch_independent_attendance_document(
    document: SheetDocument,
    source: dict[str, Any],
    payload: NoteSheetPatchRequest,
    *,
    sheet_id: int,
    workbook_id: int | None,
    access: NoteSheetResourceAccess,
    current_user: User | None,
) -> NoteSheetPatchResponse:
    """Apply identity-addressed cell edits to the attendance-owned database."""

    from types import SimpleNamespace

    from xlsln.kq5034.engine.client import (
        AttendanceVersionConflict,
        LocalAttendanceSheetClient,
    )

    reference = SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id)
    client = LocalAttendanceSheetClient()
    current_source = source
    operations = list(payload.ops)

    for _attempt in range(4):
        current_version = max(int(current_source.get("version") or 1), 1)
        normalized = _normalize_document_json(deepcopy(dict(current_source.get("document_json") or {})))
        operations = list(payload.ops)
        if int(payload.base_version) != current_version:
            operations = _rebase_stale_cell_patch_ops(normalized, operations)

        columns = _normalize_document_columns(normalized)
        rows = _extract_document_rows(normalized)
        _validate_note_sheet_patch_access(
            access=access,
            current_user=current_user,
            operations=operations,
            columns=columns,
            rows=rows,
        )

        next_document, updated_cell_count = _apply_note_sheet_patch_ops(normalized, operations)
        next_document = _strip_formula_cell_rich_text(next_document)
        next_document = _remove_orphan_document_entity_cells(next_document)
        next_document, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(next_document)

        if next_document == normalized:
            return NoteSheetPatchResponse(
                sheet_id=sheet_id,
                version=current_version,
                applied_op_count=len(operations),
                updated_cell_count=updated_cell_count,
            )

        try:
            result = client.replace_document(
                reference,
                next_document,
                expected_version=current_version,
            )
        except AttendanceVersionConflict:
            current_source = client.get_document(reference)
            continue

        attributes.set_committed_value(document, "document_json", result["document_json"])
        attributes.set_committed_value(document, "version", int(result["version"]))
        attributes.set_committed_value(document, "updated_at", float(result["updated_at"]))
        _broadcast_sheet_resource_update(
            document,
            mutation_id=payload.mutation_id,
            client_instance_id=payload.client_instance_id,
            source_kind="user" if current_user is not None else "system",
        )
        return NoteSheetPatchResponse(
            sheet_id=sheet_id,
            version=int(result["version"]),
            applied_op_count=len(operations),
            updated_cell_count=updated_cell_count,
        )

    raise HTTPException(status_code=409, detail="工作表正在被频繁更新，请稍后重试")


@router.get("/sheets/{sheet_id}", response_model=NoteSheetDetailResponse)
def get_note_sheet(
    sheet_id: int,
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=MAX_NOTE_SHEET_PAGE_SIZE),
    paginate: bool | None = Query(default=None),
    workbook_id: int | None = Query(default=None, ge=1),
    include_workbook_context: bool = Query(default=True),
    x_codeyun_boot_perf: str | None = Header(default=None, alias="X-CodeYun-BootPerf"),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    timings: list[tuple[str, float]] | None = [] if x_codeyun_boot_perf else None
    checkpoint = time.perf_counter()
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
        include_document_json=False,
        timings=timings,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve")
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if independent_attendance is not None:
        payload = _build_independent_attendance_detail_payload(
            session,
            document,
            independent_attendance,
            access=access,
            workbook=workbook,
            current_user=current_user,
            page=page,
            page_size=page_size,
            paginate=paginate,
            include_workbook_context=include_workbook_context,
        )
        result = NoteSheetDetailResponse.model_validate(payload)
        _record_note_sheet_timing(timings, checkpoint, "payload_total")
        if timings is not None:
            response.headers["Server-Timing"] = _format_note_sheet_server_timing(timings)
        return result
    snapshot = _get_sheet_page_snapshot(
        session,
        document,
        workbook=workbook,
        page=page,
        page_size=page_size,
        paginate=paginate,
        include_workbook_context=include_workbook_context,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "page_snapshot")
    if snapshot is not None:
        result = NoteSheetDetailResponse.model_validate(
            _serialize_sheet_detail_from_page_snapshot(
                document,
                snapshot,
                access=access,
            ),
        )
        _record_note_sheet_timing(timings, checkpoint, "payload_total")
        if timings is not None:
            response.headers["Server-Timing"] = _format_note_sheet_server_timing(timings)
        return result

    document_json = _get_cached_sheet_document_json(session, document)
    attributes.set_committed_value(document, "document_json", document_json)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "document_json")
    payload = _build_note_sheet_detail_payload(
        session,
        document,
        access=access,
        workbook=workbook,
        current_user=current_user,
        page=page,
        page_size=page_size,
        paginate=paginate,
        include_workbook_context=include_workbook_context,
        timings=timings,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "build_payload")
    _store_sheet_page_snapshot(
        session,
        document,
        workbook=workbook,
        page=page,
        page_size=page_size,
        paginate=paginate,
        include_workbook_context=include_workbook_context,
        payload=payload,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "snapshot_store")
    result = NoteSheetDetailResponse.model_validate(payload)
    _record_note_sheet_timing(timings, checkpoint, "payload_total")
    if timings is not None:
        response.headers["Server-Timing"] = _format_note_sheet_server_timing(timings)
    return result


@router.post("/sheets/{sheet_id}/query")
def query_note_sheet(
    sheet_id: int,
    payload: NoteSheetQueryRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if independent_attendance is not None:
        return _build_independent_attendance_detail_payload(
            session,
            document,
            independent_attendance,
            access=access,
            workbook=workbook,
            current_user=current_user,
            page=payload.page,
            page_size=payload.page_size,
            paginate=payload.paginate,
            include_workbook_context=payload.include_workbook_context,
            column_filters=payload.column_filters,
            row_filter_programs=payload.row_filter_programs,
        )
    _sync_attendance_questionnaire_sheet_document(session, document)
    full_document = _normalize_registration_sheet_header_persisted(session, document)
    workbook_items, parent_workbook_id = _get_sheet_workbook_context(
        session,
        document,
        current_user,
        workbook=workbook,
        include_workbook_context=payload.include_workbook_context,
    )
    full_document, _header_link_count = _apply_course_attendance_header_links_for_response(session, document, full_document)
    if _header_link_count:
        full_document = _normalize_document_json(full_document)
    # Keep query responses consistent with detail responses: Step3 exclusively
    # owns attendance progress/refund cell styling for every course category.
    document_paginate_enabled, document_page_size = _get_normalized_document_pagination_settings(full_document)
    effective_paginate = document_paginate_enabled if payload.paginate is None else payload.paginate

    if effective_paginate:
        page_document, pagination = _build_filtered_paged_document(
            full_document,
            page=payload.page,
            page_size=payload.page_size if payload.page_size is not None else document_page_size,
            column_filters=payload.column_filters,
            row_filter_programs=payload.row_filter_programs,
            assume_normalized=True,
        )
    else:
        page_document = full_document
        pagination = None

    return _serialize_sheet_detail(
        document,
        workbook_items=workbook_items,
        parent_workbook_id=parent_workbook_id,
        document_json=page_document,
        pagination=pagination,
        access=access,
        defined_names_context=_build_sheet_defined_names_context(
            session,
            document,
            workbook,
        ),
    )


@router.get("/sheets/{sheet_id}/column-options", response_model=NoteSheetColumnOptionsResponse)
def get_note_sheet_column_options(
    sheet_id: int,
    column_index: int = Query(..., ge=0),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    _sync_attendance_questionnaire_sheet_document(session, document)
    return _build_note_sheet_column_options_response(document, column_index=column_index)


@router.get("/sheets/{sheet_id}/table", response_model=NoteSheetTableResponse)
def get_note_sheet_table(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    include_grid: bool = Query(default=False),
    value_mode: Literal["text", "raw"] = Query(default="text"),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
    trusted_device: Any | None = Depends(_get_optional_trusted_device),
):
    """Read a structured sheet table; storage layout and formulas stay internal."""

    document, _access, workbook = _get_note_sheet_for_table_or_404(
        session,
        current_user,
        trusted_device,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if independent_attendance is not None:
        from types import SimpleNamespace
        from xlsln.kq5034.engine.client import LocalAttendanceSheetClient

        return LocalAttendanceSheetClient().get_table(
            SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id),
            include_grid=include_grid,
        )
    return _build_note_sheet_table_response(
        document,
        workbook=workbook,
        include_grid=include_grid,
        value_mode=value_mode,
        defined_names=_defined_names_for_formula(session, document, workbook),
    )


@router.get("/sheets/{sheet_id}/export")
def export_note_sheet(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
    trusted_device: Any | None = Depends(_get_optional_trusted_device),
):
    document, _access, workbook = _get_note_sheet_for_table_or_404(
        session,
        current_user,
        trusted_device,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if independent_attendance is not None:
        from types import SimpleNamespace
        from xlsln.kq5034.engine.client import LocalAttendanceSheetClient

        table = NoteSheetTableResponse.model_validate(
            LocalAttendanceSheetClient().get_table(
                SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id),
                include_grid=True,
            )
        )
    else:
        table = _build_note_sheet_table_response(
            document,
            workbook=workbook,
            include_grid=True,
            value_mode="text",
            defined_names=_defined_names_for_formula(session, document, workbook),
        )
    # Standalone sheet pages open without workbook_id; resolving the owning
    # workbook keeps both the download name and the 报名表 lookup identical to the
    # workbook view.
    export_workbook = _resolve_workbook_for_sheet(session, document, workbook)
    document_json = dict(document.document_json or {})
    text_columns: set[str] = set()
    if _is_attendance_export_sheet(document):
        phone_map = _resolve_attendance_export_phone_map(session, current_user, export_workbook)
        table, document_json = _customize_attendance_export(table, document_json, phone_map=phone_map)
        if phone_map is not None:
            text_columns.add(ATTENDANCE_EXPORT_PHONE_HEADER)
    raw_bytes = _build_sheet_export_workbook_bytes(
        table,
        document_json=document_json,
        text_columns=text_columns,
    )
    filename = _sheet_export_filename(export_workbook, document)
    return StreamingResponse(
        io.BytesIO(raw_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@router.get("/sheets/{sheet_id}/attendance-export")
def export_note_sheet_attendance_table(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行表格动作的权限")

    target_workbook = _resolve_workbook_for_sheet(session, document, workbook)
    registration_document = (
        _get_workbook_sheet_by_key_or_title(
            session,
            target_workbook,
            sheet_key="registration",
            title="报名表",
        )
        if target_workbook is not None
        else None
    )
    if registration_document is not None:
        registration_access = _resolve_sheet_resource_access(
            session,
            registration_document,
            current_user,
            workbook=target_workbook,
        )
        if not registration_access.capabilities.can_read:
            raise HTTPException(status_code=403, detail="没有读取报名表的权限")

    table = _build_note_sheet_table_response(
        document,
        workbook=target_workbook,
        include_grid=False,
        value_mode="text",
        defined_names=_defined_names_for_formula(session, document, target_workbook),
    )
    raw_bytes = _build_attendance_export_workbook_bytes(
        table,
        phone_map=_build_registration_phone_map(registration_document),
    )
    filename = _attendance_export_filename(target_workbook, document)
    return StreamingResponse(
        io.BytesIO(raw_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@router.post("/sheets/{sheet_id}/attendance/course-update-data", response_model=AttendanceCourseUpdateDataResponse)
def update_note_sheet_attendance_course_data(
    sheet_id: int,
    payload: AttendanceCourseUpdateDataRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行表格动作的权限")

    if independent_source is not None:
        from xlsln.kq5034.engine.client import LocalAttendanceSheetClient
        result = LocalAttendanceSheetClient().update_course_data(
            sheet_id=sheet_id, course_type=payload.course_type,
            course_name=payload.course_name, include_frozen=payload.include_frozen,
        )
        _bind_independent_attendance_document(document, sheet_id=sheet_id, workbook_id=workbook_id)
        _broadcast_sheet_resource_update(document)
        return result

    if payload.course_type == "nianzhu":
        from backend.core.attendance.nianzhu_course_sheets import (
            compact_nianzhu_course_sheet_step2,
            rebuild_nianzhu_attendance_from_course_sheets,
        )

        step2_summary = compact_nianzhu_course_sheet_step2(
            session,
            attendance_sheet_id=sheet_id,
            course_name=payload.course_name,
        )
        step3_summary = rebuild_nianzhu_attendance_from_course_sheets(
            session,
            attendance_sheet_id=sheet_id,
            active_only=True,
            course_name=payload.course_name,
        )
        session.commit()
        step3_response = {
            "sheet_id": int(sheet_id),
            "course_name": payload.course_name,
            **step3_summary,
            "message": (
                f"当前 CodeYun 实例已执行念住闯关 step3："
                f"从课程存储 sheet 重建 {step3_summary.get('rows', 0)} 行，"
                f"更新 {step3_summary.get('updated_rows', 0)} 行/"
                f"{step3_summary.get('updated_cells', 0)} 格，"
                f"渲染 {step3_summary.get('styled_cells', 0)} 格"
            ),
        }
        return {"step2": {"step2": step2_summary, "rebuild": None}, "step3": step3_response}

    from backend.core.attendance.fanbei_schedule import (
        _run_fanbei_attendance_step2_local,
        run_fanbei_attendance_step3_for_sheet,
    )

    step2_message = _run_fanbei_attendance_step2_local()
    step3_response = run_fanbei_attendance_step3_for_sheet()
    return {"step2": {"message": step2_message}, "step3": step3_response}


@router.patch("/sheets/{sheet_id}/table", response_model=NoteSheetTablePatchResponse)
def patch_note_sheet_table(
    sheet_id: int,
    payload: NoteSheetTablePatchRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
    trusted_device: Any | None = Depends(_get_optional_trusted_device),
):
    """Atomically validate, apply and persist a structured table mutation batch."""

    document, access, workbook = _get_note_sheet_for_table_or_404(
        session,
        current_user,
        trusted_device,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if current_user is None and trusted_device is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if payload.expected_version is not None and int(document.version or 1) != payload.expected_version:
        raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入")
    if not payload.operations:
        raise HTTPException(status_code=400, detail="缺少表格操作")

    if independent_attendance is not None:
        from types import SimpleNamespace
        from xlsln.kq5034.engine.client import AttendanceVersionConflict, LocalAttendanceSheetClient

        try:
            result = LocalAttendanceSheetClient().patch_table(
                SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id),
                [operation.model_dump() for operation in payload.operations],
                expected_version=payload.expected_version,
            )
        except AttendanceVersionConflict as exc:
            raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入") from exc
        _bind_independent_attendance_document(
            document,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
        )
        workbook_items = _list_workbook_refs_for_sheet_ids(
            session,
            [document.id],
            current_user,
        ).get(document.id, [])
        parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
        sheet = NoteSheetDetailResponse.model_validate(
            _serialize_sheet_detail(
                document,
                workbook_items=workbook_items,
                parent_workbook_id=parent_workbook_id,
                access=access,
            )
        )
        _broadcast_sheet_resource_update(document)
        return NoteSheetTablePatchResponse(
            sheet=sheet,
            table=NoteSheetTableResponse.model_validate(result["table"]),
            updated_cell_count=int(result.get("updated_cell_count") or 0),
            updated_row_count=int(result.get("updated_row_count") or 0),
        )

    current_document = dict(document.document_json or {})
    next_document, updated_cell_count, updated_row_count = _apply_note_sheet_table_patch(
        current_document,
        payload.operations,
    )


    if _is_registration_sheet(document):
        next_document, _registration_header_changed = _normalize_registration_sheet_header_document(next_document)
    next_document, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(next_document)
    if next_document != current_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id if current_user is not None else None
        document.updated_at = time.time()
        session.add(document)
        _invalidate_sheet_page_snapshots(session, document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)

    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    sheet = NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            access=access,
        ),
    )
    return NoteSheetTablePatchResponse(
        sheet=sheet,
        table=_build_note_sheet_table_response(
            document,
            workbook=workbook,
            include_grid=False,
            defined_names=_defined_names_for_formula(session, document, workbook),
        ),
        updated_cell_count=updated_cell_count,
        updated_row_count=updated_row_count,
    )


@router.patch("/sheets/{sheet_id}/cells", response_model=NoteSheetCellPatchResponse)
def patch_note_sheet_cells(
    sheet_id: int,
    payload: NoteSheetCellPatchRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    editable_columns = list(access.capabilities.editable_data_columns)
    if not access.capabilities.can_edit_data and not editable_columns:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if access.capabilities.can_edit_data and current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if payload.base_version is not None and int(payload.base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入")
    if not payload.operations:
        raise HTTPException(status_code=400, detail="缺少单元格操作")

    current_document = dict(document.document_json or {})
    normalized = _normalize_document_json(current_document)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    allowed_columns = {
        int(index)
        for index in editable_columns
        if 0 <= int(index) < len(columns)
    }
    can_edit_all_data = bool(access.capabilities.can_edit_data)
    next_rows = list(rows)
    updated_cell_count = 0
    changed_cells: list[dict[str, Any]] = []

    for operation in payload.operations:
        row_index = int(operation.row_index)
        column_index = int(operation.column_index)
        if column_index < 0 or column_index >= len(columns):
            raise HTTPException(status_code=400, detail="列号超出表格范围")
        if row_index < 0 or row_index >= len(next_rows):
            raise HTTPException(status_code=400, detail="行号超出表格范围")
        if not can_edit_all_data and column_index not in allowed_columns:
            raise HTTPException(status_code=403, detail="游客只能编辑开放列")

        current_row = next_rows[row_index]
        current_cells = _normalize_sheet_row(current_row, len(columns))
        next_value = operation.value
        if _normalize_restricted_cell_value(current_cells[column_index]) == _normalize_restricted_cell_value(next_value):
            continue
        next_rows[row_index] = _set_row_cell_value(current_row, columns, column_index, next_value)
        updated_cell_count += 1
        changed_cells.append({
            "type": "set_cell",
            "row_index": row_index,
            "column": column_index,
            "value": next_value,
        })

    if independent_attendance is not None:
        if changed_cells:
            from types import SimpleNamespace
            from xlsln.kq5034.engine.client import AttendanceVersionConflict, LocalAttendanceSheetClient

            try:
                result = LocalAttendanceSheetClient().patch_table(
                    SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id),
                    changed_cells,
                    expected_version=payload.base_version,
                )
            except AttendanceVersionConflict as exc:
                raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入") from exc
            version = int(result["sheet"]["version"])
        else:
            version = int(document.version or 1)
        _broadcast_sheet_resource_update(document)
        return NoteSheetCellPatchResponse(
            sheet_id=sheet_id,
            version=version,
            updated_cell_count=updated_cell_count,
        )

    if updated_cell_count > 0:
        next_document = _replace_document_data_rows(normalized, next_rows)
        next_document = _strip_formula_cell_rich_text(next_document)
        next_document = _remove_orphan_document_entity_cells(next_document)
        next_document, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(next_document)
        if _is_registration_sheet(document):
            next_document, _registration_header_changed = _normalize_registration_sheet_header_document(next_document)
        if _is_attendance_questionnaire_data_sheet(document):
            next_document, _links_changed = _sync_attendance_questionnaire_course_links(session, next_document)
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id if current_user is not None else None
        document.updated_at = time.time()
        session.add(document)
        _invalidate_sheet_page_snapshots(session, document)
        session.commit()
        session.refresh(document)
        if _is_attendance_questionnaire_data_sheet(document):
            _sync_attendance_questionnaire_entry_statuses(session, next_document)
        _broadcast_sheet_resource_update(document)

    if _is_attendance_questionnaire_data_sheet(document):
        _sync_attendance_questionnaire_entry_statuses(session, dict(document.document_json or {}))

    return NoteSheetCellPatchResponse(
        sheet_id=_require_sheet_numeric_id(document),
        version=int(document.version or 1),
        updated_cell_count=updated_cell_count,
    )


@router.post("/sheets/{sheet_id}/patch", response_model=NoteSheetPatchResponse)
def patch_note_sheet(
    sheet_id: int,
    payload: NoteSheetPatchRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not payload.ops:
        raise HTTPException(status_code=400, detail="缺少表格操作")
    if independent_attendance is not None:
        return _patch_independent_attendance_document(
            document,
            independent_attendance,
            payload,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
            access=access,
            current_user=current_user,
        )

    operations = list(payload.ops)
    updated_cell_count = 0
    next_document: dict[str, Any] | None = None
    persisted = False

    # A normal ORM read-modify-write is not an optimistic lock: two sessions
    # can both observe version N and silently overwrite each other.  Compare
    # the version in the UPDATE itself, then rebase and retry when another
    # writer wins the race between our read and commit.
    for _attempt in range(4):
        current_version = max(int(document.version or 1), 1)
        current_document = dict(document.document_json or {})
        operations = list(payload.ops)
        if int(payload.base_version) != current_version:
            operations = _rebase_stale_cell_patch_ops(current_document, operations)
        columns = _normalize_document_columns(current_document)
        rows = _extract_document_rows(current_document)
        _validate_note_sheet_patch_access(
            access=access,
            current_user=current_user,
            operations=operations,
            columns=columns,
            rows=rows,
        )

        use_cell_fast_path = _can_apply_note_sheet_cell_patch_fast(document, current_document, operations)
        if use_cell_fast_path:
            next_document, updated_cell_count = _apply_note_sheet_cell_patch_ops_fast(current_document, operations)
        else:
            next_document, updated_cell_count = _apply_note_sheet_patch_ops(current_document, operations)
            next_document = _strip_formula_cell_rich_text(next_document)
            next_document = _remove_orphan_document_entity_cells(next_document)
            next_document, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(
                next_document,
                assume_normalized=True,
            )
        if _is_registration_sheet(document):
            next_document, _registration_header_changed = _normalize_registration_sheet_header_document(next_document)
        if _is_attendance_questionnaire_data_sheet(document):
            next_document, _links_changed = _sync_attendance_questionnaire_course_links(session, next_document)

        if next_document == current_document:
            break

        result = session.exec(
            update(SheetDocument)
            .where(SheetDocument.id == document.id)
            .where(SheetDocument.version == current_version)
            .values(
                document_json=next_document,
                version=current_version + 1,
                updated_by_user_id=current_user.id if current_user is not None else None,
                updated_at=time.time(),
            )
        )
        if int(result.rowcount or 0) == 1:
            _invalidate_sheet_page_snapshots(session, document)
            session.commit()
            session.expire_all()
            refreshed = session.get(SheetDocument, document.id)
            if refreshed is None:
                raise HTTPException(status_code=404, detail="工作表不存在")
            document = refreshed
            persisted = True
            break

        session.rollback()
        session.expire_all()
        refreshed = session.get(SheetDocument, document.id)
        if refreshed is None:
            raise HTTPException(status_code=404, detail="工作表不存在")
        document = refreshed
    else:
        raise HTTPException(status_code=409, detail="工作表正在被频繁更新，请稍后重试")

    if persisted and next_document is not None:
        if _is_attendance_questionnaire_data_sheet(document):
            _sync_attendance_questionnaire_entry_statuses(session, next_document)
        _broadcast_sheet_resource_update(
            document,
            mutation_id=payload.mutation_id,
            client_instance_id=payload.client_instance_id,
            source_kind="user" if current_user is not None else "system",
        )

    if _is_attendance_questionnaire_data_sheet(document):
        _sync_attendance_questionnaire_entry_statuses(session, dict(document.document_json or {}))

    return NoteSheetPatchResponse(
        sheet_id=_require_sheet_numeric_id(document),
        version=int(document.version or 1),
        applied_op_count=len(operations),
        updated_cell_count=updated_cell_count,
    )


@router.websocket("/ws/resources/sheet/{sheet_id}")
async def websocket_sheet_resource_updates(websocket: WebSocket, sheet_id: int):
    room = _sheet_resource_update_room(sheet_id)
    await ws_manager.connect(websocket, room)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, room)
    except Exception:
        ws_manager.disconnect(websocket, room)


@router.get("/sheets/{sheet_id}/access", response_model=NoteSheetResourceAccessResponse)
def get_sheet_access(
    sheet_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(session, current_user, sheet_id, required_role="manager")
    return _build_resource_access_response(
        session,
        resource_type=RESOURCE_TYPE_SHEET,
        numeric_id=_require_sheet_numeric_id(document),
        resource_id=_sheet_resource_id(document),
        access=access,
    )


@router.get("/sheets/{sheet_id}/defined-names", response_model=NoteSheetDefinedNamesResponse)
def get_sheet_defined_names_endpoint(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if independent_attendance is not None and independent_attendance.get("defined_names_context"):
        return NoteSheetDefinedNamesResponse.model_validate(
            independent_attendance["defined_names_context"]
        )
    workbook_names = _get_workbook_defined_names(session, workbook)
    worksheet_names = _get_sheet_defined_names(dict(document.document_json or {}))
    return NoteSheetDefinedNamesResponse(
        workbook_id=_require_workbook_numeric_id(workbook) if workbook is not None else None,
        sheet_id=_require_sheet_numeric_id(document),
        sheet_version=int(document.version or 1),
        workbook=workbook_names,
        worksheet=worksheet_names,
        worksheets=[{
            "sheet_id": _require_sheet_numeric_id(document),
            "sheet_title": document.title or "未命名工作表",
            "sheet_version": int(document.version or 1),
            "names": worksheet_names,
        }],
        effective=_merge_effective_defined_names(workbook_names, worksheet_names),
    )


@router.put("/sheets/{sheet_id}/defined-names", response_model=NoteSheetDefinedNamesResponse)
def update_sheet_defined_names_endpoint(
    sheet_id: int,
    payload: NoteSheetDefinedNamesUpdateRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_config:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if payload.base_version is not None and int(payload.base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入")

    current_document = dict(document.document_json or {})
    next_document = _replace_sheet_defined_names(current_document, payload.names)
    if independent_source is not None:
        _replace_independent_attendance_summary_document(
            document, independent_source, next_document,
            sheet_id=sheet_id, workbook_id=workbook_id,
        )
    elif next_document != current_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _prewarm_default_sheet_page_snapshot(
            session,
            document,
            access=access,
            workbook=workbook,
            current_user=current_user,
            document_json=next_document,
        )
        _broadcast_sheet_resource_update(document)

    if independent_source is not None:
        refreshed = _bind_independent_attendance_document(document, sheet_id=sheet_id, workbook_id=workbook_id)
        if refreshed.get("defined_names_context"):
            return NoteSheetDefinedNamesResponse.model_validate(refreshed["defined_names_context"])
    workbook_names = _get_workbook_defined_names(session, workbook)
    worksheet_names = _get_sheet_defined_names(dict(document.document_json or {}))
    return NoteSheetDefinedNamesResponse(
        workbook_id=_require_workbook_numeric_id(workbook) if workbook is not None else None,
        sheet_id=_require_sheet_numeric_id(document),
        sheet_version=int(document.version or 1),
        workbook=workbook_names,
        worksheet=worksheet_names,
        worksheets=[{
            "sheet_id": _require_sheet_numeric_id(document),
            "sheet_title": document.title or "未命名工作表",
            "sheet_version": int(document.version or 1),
            "names": worksheet_names,
        }],
        effective=_merge_effective_defined_names(workbook_names, worksheet_names),
    )


@router.put("/sheets/{sheet_id}/access", response_model=NoteSheetResourceAccessResponse)
def update_sheet_access(
    sheet_id: int,
    payload: NoteSheetResourceAccessUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access, _workbook = _get_note_sheet_or_404(session, current_user, sheet_id, required_role="manager")
    _save_resource_access_grants(
        session,
        resource_type=RESOURCE_TYPE_SHEET,
        resource_id=_sheet_resource_id(document),
        payload=payload,
        current_user=current_user,
    )
    session.commit()
    access = _resolve_sheet_resource_access(session, document, current_user)
    return _build_resource_access_response(
        session,
        resource_type=RESOURCE_TYPE_SHEET,
        numeric_id=_require_sheet_numeric_id(document),
        resource_id=_sheet_resource_id(document),
        access=access,
    )


@router.put("/sheets/{sheet_id}", response_model=NoteSheetDetailResponse)
def update_note_sheet(
    sheet_id: int,
    payload: NoteSheetUpdateRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    editable_columns = list(access.capabilities.editable_data_columns)
    if not access.capabilities.can_edit_data and not editable_columns:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if access.capabilities.can_edit_data and current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    next_title = (
        _normalize_title(payload.title, default_value=document.title or "未命名表格")
        if payload.title is not None and access.capabilities.can_edit_config
        else document.title
    )
    if payload.base_version is not None and int(payload.base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="工作表已更新，请刷新后重试")

    if independent_source is not None and next_title != document.title:
        raise HTTPException(status_code=422, detail="请通过考勤工作簿管理修改表名")
    current_document = dict(document.document_json or {})
    if payload.document_json is None:
        next_document = current_document
    else:
        _reject_default_blank_overwrite(current_document, payload.document_json)
        if payload.page_patch is None:
            _reject_paginated_document_truncation(current_document, payload.document_json)
        if access.capabilities.can_edit_data:
            if payload.page_patch is None:
                next_document = _normalize_document_json(payload.document_json)
            else:
                next_document = _merge_paged_document(current_document, payload.document_json, payload.page_patch)
        else:
            incoming_document = (
                _normalize_document_json(payload.document_json)
                if payload.page_patch is None
                else _merge_paged_document(current_document, payload.document_json, payload.page_patch)
            )
            next_document = _apply_restricted_data_column_update(current_document, incoming_document, editable_columns)

    next_document = _strip_formula_cell_rich_text(next_document)
    next_document = _remove_orphan_document_entity_cells(next_document)
    next_document, _formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(next_document)
    if _is_registration_sheet(document):
        next_document, _registration_header_changed = _normalize_registration_sheet_header_document(next_document)

    if _is_attendance_summary_document(session, document):
        next_document, _online_links_preserved_count = _preserve_attendance_summary_online_sheet_links(
            current_document,
            next_document,
        )
        next_document, _online_links_repaired_count = _repair_attendance_summary_online_sheet_links(next_document)

    if _is_attendance_questionnaire_data_sheet(document):
        next_document, _links_changed = _sync_attendance_questionnaire_course_links(session, next_document)

    if independent_source is not None:
        independent_source = _replace_independent_attendance_summary_document(
            document, independent_source, next_document,
            sheet_id=sheet_id, workbook_id=workbook_id,
        )
    elif document.title != next_title or current_document != next_document:
        document.title = next_title
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id if current_user is not None else None
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        if _is_attendance_questionnaire_data_sheet(document):
            _sync_attendance_questionnaire_entry_statuses(session, next_document)
        _prewarm_default_sheet_page_snapshot(
            session,
            document,
            access=access,
            workbook=workbook,
            current_user=current_user,
            document_json=next_document,
        )
        _broadcast_sheet_resource_update(document)

    if _is_attendance_questionnaire_data_sheet(document):
        _sync_attendance_questionnaire_entry_statuses(session, dict(document.document_json or {}))

    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    if independent_source is not None:
        for field in ("title", "engine", "version", "updated_at", "document_json"):
            attributes.set_committed_value(document, field, independent_source[field])
    response_document = dict(document.document_json or {})
    response_pagination: NoteSheetPaginationResponse | None = None
    response_paginate_enabled, _response_page_size = _get_document_pagination_settings(response_document)
    if payload.document_json is not None and payload.page_patch is not None:
        response_document = _normalize_document_json(payload.document_json)
        if response_paginate_enabled:
            response_pagination = _build_workspace_pagination(
                page_patch=payload.page_patch,
                total_rows=len(_extract_document_rows(dict(document.document_json or {}))),
                current_row_count=len(_extract_document_rows(response_document)),
            )

    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            document_json=response_document,
            pagination=response_pagination,
            access=access,
        ),
    )


@router.post("/sheets/{sheet_id}/import-excel-reset", response_model=NoteSheetExcelImportResponse)
async def import_note_sheet_excel_reset(
    sheet_id: int,
    file: UploadFile = File(...),
    instruction: str = Form(default=""),
    mode: Literal["append", "reset", "sync"] = Form(default="reset"),
    action_document_row: int | None = Form(default=None),
    action_column: int | None = Form(default=None),
    base_version: int | None = Form(default=None, ge=1),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data:
        raise HTTPException(status_code=403, detail="导入 Excel 需要完整编辑权限")
    if base_version is not None and int(base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格数据已有新版本，请刷新后重试")

    filename = str(file.filename or "").strip()
    suffix = Path(filename).suffix.lower()
    if suffix not in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        raise HTTPException(status_code=400, detail="请上传 .xlsx 或 .xlsm Excel 文件")

    raw_bytes = await file.read()
    workbook_payload = _extract_excel_workbook_payload(raw_bytes, filename or "未命名.xlsx")
    current_document = _normalize_document_json(dict(document.document_json or {}))
    import_rows, extra_columns, warnings, mapping_notes = await run_in_threadpool(
        _run_note_sheet_excel_import_deepseek,
        document_json=current_document,
        workbook_payload=workbook_payload,
        instruction=instruction,
        session=session,
        current_user=current_user,
        action_document_row=action_document_row,
        action_column=action_column,
        mode=mode,
    )
    # AI normalization can take minutes. Re-read the sheet before committing so
    # an update that happened during inference cannot be overwritten by a stale
    # document snapshot.
    if independent_source is not None:
        initial_version = int(independent_source["version"])
        independent_source = _bind_independent_attendance_document(
            document, sheet_id=sheet_id, workbook_id=workbook_id,
        )
        if independent_source is None or int(independent_source["version"]) != initial_version:
            raise HTTPException(status_code=409, detail="表格数据在导入处理中已更新，请刷新后重试")
    else:
        session.refresh(document)
    if base_version is not None and int(base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格数据在导入处理中已更新，请刷新后重试")
    current_document = _normalize_document_json(dict(document.document_json or {}))
    effective_document, _effective_extra_columns = _append_document_extra_columns_for_excel_import(
        current_document,
        extra_columns,
    )
    effective_columns = _normalize_document_columns(effective_document)
    import_rows, grouped_sequence_count, source_field_count = _prefer_registration_group_sequences_from_workbook(
        workbook_payload=workbook_payload,
        rows=import_rows,
        columns=effective_columns,
    )
    if grouped_sequence_count:
        mapping_notes = [
            *mapping_notes,
            f"检测到源 Excel 中存在分组学号，已优先使用分组序号覆盖 {grouped_sequence_count} 行",
        ]
    if source_field_count:
        mapping_notes = [
            *mapping_notes,
            f"已按源 Excel 补正提交时间、商户订单号、订单金额等字段 {source_field_count} 行",
        ]
    skipped_duplicate_count = 0
    matched_existing_row_count = 0
    removed_existing_row_count = 0
    preserved_existing_cell_count = 0
    if mode == "append":
        import_rows, skipped_duplicate_count = _filter_duplicate_excel_import_payment_order_rows(
            effective_document,
            import_rows,
            effective_columns,
        )
        if import_rows:
            next_document, preserved_row_count = _append_document_rows_for_excel_import(
                current_document,
                import_rows,
                extra_columns=extra_columns,
            )
            imported_count = max(0, len(_extract_document_rows(next_document)) - len(_extract_document_rows(current_document)))
        else:
            next_document = current_document
            preserved_row_count = len(_extract_document_rows(current_document))
            imported_count = 0
            extra_columns = []
    else:
        if mode == "sync":
            (
                import_rows,
                matched_existing_row_count,
                removed_existing_row_count,
                preserved_existing_cell_count,
            ) = _sync_registration_import_rows_with_existing(
                effective_document,
                import_rows,
                effective_columns,
            )
            mapping_notes = [
                *mapping_notes,
                (
                    f"已按上传名单同步：匹配并保留 {matched_existing_row_count} 名现有学员的已知字段，"
                    f"移除 {removed_existing_row_count} 名未列入上传名单的原表人员"
                ),
            ]
        next_document, preserved_row_count = _replace_document_rows_for_excel_import(
            current_document,
            import_rows,
            extra_columns=extra_columns,
            action_document_row=action_document_row,
            action_column=action_column,
        )
        imported_count = len(import_rows)

    if _is_attendance_questionnaire_data_sheet(document):
        next_document, _links_changed = _sync_attendance_questionnaire_course_links(session, next_document)

    next_document = _remove_orphan_document_entity_cells(next_document)

    if independent_source is not None:
        independent_source = _replace_independent_attendance_summary_document(
            document, independent_source, next_document,
            sheet_id=sheet_id, workbook_id=workbook_id,
        )
    elif current_document != next_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _prewarm_default_sheet_page_snapshot(
            session,
            document,
            access=access,
            workbook=workbook,
            current_user=current_user,
            document_json=next_document,
        )
        _broadcast_sheet_resource_update(document)

    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    if independent_source is not None:
        for field in ("title", "engine", "version", "updated_at", "document_json"):
            attributes.set_committed_value(document, field, independent_source[field])
    detail = NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            document_json=dict(document.document_json or {}),
            access=access,
        ),
    )
    return NoteSheetExcelImportResponse(
        sheet=detail,
        imported_count=imported_count,
        preserved_row_count=preserved_row_count,
        skipped_duplicate_count=skipped_duplicate_count,
        matched_existing_row_count=matched_existing_row_count,
        removed_existing_row_count=removed_existing_row_count,
        preserved_existing_cell_count=preserved_existing_cell_count,
        extra_columns=extra_columns,
        warnings=warnings,
        mapping_notes=mapping_notes,
    )


@router.post(
    "/sheets/{sheet_id}/clockin/link-detection-runs",
    response_model=NoteSheetClockinLinkDetectionRunResponse,
)
def start_note_sheet_clockin_link_detection_run(
    sheet_id: int,
    payload: NoteSheetClockinLinkDetectionRunRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行打卡链接检测的权限")
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    runtime = resolve_ai_app_runtime_config(
        session=session,
        current_user=current_user,
        app_id=AI_APP_NOTE_SHEET_CLOCKIN_LINK_DETECTION,
    )
    return _start_clockin_link_detection_run(
        sheet_id=_require_sheet_numeric_id(document),
        workbook_id=workbook_id,
        current_user=current_user,
        provider_id='cc',
        model='',
        force_restart=payload.force_restart,
    )


@router.get(
    "/sheets/{sheet_id}/clockin/link-detection-runs/active",
    response_model=NoteSheetClockinLinkDetectionRunResponse,
)
def get_note_sheet_active_clockin_link_detection_run(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    run = _get_active_clockin_link_detection_run_snapshot(_require_sheet_numeric_id(document))
    sheet = _serialize_note_sheet_action_detail(session, document, access, current_user) if run is not None else None
    return _serialize_clockin_link_detection_run(
        run,
        sheet=sheet,
        sheet_id=_require_sheet_numeric_id(document),
        workbook_id=workbook_id,
    )


@router.get(
    "/sheets/{sheet_id}/clockin/link-detection-runs/{run_id}",
    response_model=NoteSheetClockinLinkDetectionRunResponse,
)
def get_note_sheet_clockin_link_detection_run(
    sheet_id: int,
    run_id: str,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    run = _get_clockin_link_detection_run_snapshot(run_id)
    if run is None or int(run.get("sheet_id") or 0) != _require_sheet_numeric_id(document):
        raise HTTPException(status_code=404, detail="打卡链接检测任务不存在")
    sheet = _serialize_note_sheet_action_detail(session, document, access, current_user)
    return _serialize_clockin_link_detection_run(run, sheet=sheet)


@router.post(
    "/sheets/{sheet_id}/registration/match-runs",
    response_model=NoteSheetRegistrationMatchRunResponse,
)
def start_note_sheet_registration_match_run(
    sheet_id: int,
    payload: NoteSheetRegistrationMatchRunRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")

    run_response = _start_registration_match_run(
        sheet_id=_require_sheet_numeric_id(document),
        workbook_id=workbook_id,
        action=payload.action,
        current_user=current_user,
        use_browser_fallback=(
            payload.use_browser_fallback
            if payload.use_browser_fallback is not None
            else _default_registration_match_browser_fallback(payload.action)
        ),
        force_restart=payload.force_restart,
    )
    return run_response


@router.get(
    "/sheets/{sheet_id}/registration/match-runs/active",
    response_model=NoteSheetRegistrationMatchRunResponse,
)
def get_note_sheet_active_registration_match_run(
    sheet_id: int,
    action: Literal["registration_order_match", "registration_user_match", "registration_composite_update"] | None = Query(default=None),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    run = _get_active_registration_match_run_snapshot(_require_sheet_numeric_id(document), action)
    sheet = _serialize_note_sheet_action_detail(session, document, access, current_user) if run is not None else None
    return _serialize_registration_match_run(
        run,
        sheet=sheet,
        sheet_id=_require_sheet_numeric_id(document),
        action=action or "",
        workbook_id=workbook_id,
    )


@router.get(
    "/sheets/{sheet_id}/registration/match-runs/{run_id}",
    response_model=NoteSheetRegistrationMatchRunResponse,
)
def get_note_sheet_registration_match_run(
    sheet_id: int,
    run_id: str,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="viewer",
        workbook_id=workbook_id,
    )
    run = _get_registration_match_run_snapshot(run_id)
    if run is None or int(run.get("sheet_id") or 0) != _require_sheet_numeric_id(document):
        raise HTTPException(status_code=404, detail="匹配任务不存在")
    sheet = _serialize_note_sheet_action_detail(session, document, access, current_user)
    return _serialize_registration_match_run(run, sheet=sheet)


@router.post(
    "/sheets/{sheet_id}/registration/update-order-match",
    response_model=NoteSheetRegistrationMatchResponse,
)
def update_note_sheet_registration_order_match(
    sheet_id: int,
    use_browser_fallback: bool = Query(default=True),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    return _run_registration_match_action(
        sheet_id=sheet_id,
        action=NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
        workbook_id=workbook_id,
        session=session,
        current_user=current_user,
        use_browser_fallback=use_browser_fallback,
    )


@router.post(
    "/sheets/{sheet_id}/registration/update-user-match",
    response_model=NoteSheetRegistrationMatchResponse,
)
def update_note_sheet_registration_user_match(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    use_browser_fallback: bool = Query(default=NOTE_SHEET_REGISTRATION_USER_BROWSER_FALLBACK_DEFAULT),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    return _run_registration_match_action(
        sheet_id=sheet_id,
        action=NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
        workbook_id=workbook_id,
        session=session,
        current_user=current_user,
        use_browser_fallback=use_browser_fallback,
    )


@router.post(
    "/sheets/{sheet_id}/registration/detect-user-id",
    response_model=NoteSheetRegistrationUserIdDetectionResponse,
)
def detect_note_sheet_registration_user_id(
    sheet_id: int,
    payload: NoteSheetRegistrationUserIdDetectionRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")
    if payload.base_version is not None and int(payload.base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格数据已有新版本，请刷新后重试")
    if workbook is None:
        raise HTTPException(status_code=400, detail="检测用户ID需要在工作簿内执行")

    attendance = _get_workbook_sheet_by_key_or_title(
        session,
        workbook,
        sheet_key="attendance",
        title="考勤表",
    )
    video_data = _get_workbook_sheet_by_key_or_title(
        session,
        workbook,
        sheet_key="video_data",
        title="视频数据",
    )
    clockin_data = _get_workbook_sheet_by_key_or_title(
        session,
        workbook,
        sheet_key="clockin_data",
        title="打卡数据",
    )
    if attendance is None or (video_data is None and clockin_data is None):
        raise HTTPException(status_code=404, detail="当前工作簿缺少考勤表或课程数据表")

    attendance_access = _resolve_sheet_resource_access(session, attendance, current_user, workbook=workbook)
    if not attendance_access.capabilities.can_edit_data:
        raise HTTPException(status_code=403, detail="没有编辑考勤表的权限")
    for related in (attendance, video_data, clockin_data):
        if related is not None:
            bound = _bind_independent_attendance_document(
                related, sheet_id=_require_sheet_numeric_id(related), workbook_id=workbook_id,
            )
            if independent_source is not None and bound is None:
                raise HTTPException(status_code=409, detail="课程数据表不属于相同运行时")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    next_document, _linked_index = _ensure_registration_linked_user_id_column(current_document)
    columns = _normalize_document_columns(next_document)
    required_columns = ["用户ID", NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN]
    missing_columns = [column for column in required_columns if column not in columns]
    if missing_columns:
        raise HTTPException(status_code=400, detail=f"报名表缺少字段：{', '.join(missing_columns)}")
    indexes = {column: columns.index(column) for column in columns}
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(next_document)]
    if payload.row_index >= len(rows):
        raise HTTPException(status_code=400, detail="报名表行不存在")

    target_row = list(rows[payload.row_index])
    row_map = dict(zip(columns, target_row))
    progress = _collect_registration_course_user_progress(
        dict(video_data.document_json or {}) if video_data is not None else None,
        dict(clockin_data.document_json or {}) if clockin_data is not None else None,
    )

    primary_user_id = _normalize_sheet_text(row_map.get("用户ID"))
    linked_user_ids: list[str] = []
    seen_linked_user_ids: set[str] = set()
    for user_id in re.split(
        r"[,，;；\s]+",
        _normalize_sheet_text(row_map.get(NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN)),
    ):
        normalized_user_id = _normalize_sheet_text(user_id)
        if normalized_user_id and normalized_user_id not in seen_linked_user_ids:
            seen_linked_user_ids.add(normalized_user_id)
            linked_user_ids.append(normalized_user_id)

    primary_has_progress = bool(
        primary_user_id
        and int(progress.get(primary_user_id, {}).get("video_count") or 0)
        + int(progress.get(primary_user_id, {}).get("clockin_count") or 0)
        > 0
    )
    linked_progress_user_ids = [
        user_id
        for user_id in linked_user_ids
        if int(progress.get(user_id, {}).get("video_count") or 0) + int(progress.get(user_id, {}).get("clockin_count") or 0) > 0
    ]
    if primary_has_progress and linked_progress_user_ids:
        _append_registration_detection_note(
            target_row,
            indexes,
            f"当前用户ID和关联用户ID均有课程数据，未改ID，已重建考勤表："
            f"{primary_user_id};{';'.join(linked_progress_user_ids)}",
        )
        rows[payload.row_index] = target_row
        next_document = _replace_document_data_rows(next_document, rows)
        rebuild_summary = _save_registration_identity_detection(
            session=session, document=document, attendance=attendance,
            next_document=next_document, current_user=current_user, workbook=workbook,
            workbook_id=workbook_id, source=independent_source, rebuild=True,
        )
        return NoteSheetRegistrationUserIdDetectionResponse(
            sheet=_serialize_note_sheet_action_detail(session, document, access, current_user),
            attendance_sheet=None,
            status="skipped",
            message="当前用户ID和关联用户ID均有课程数据，未改ID，已重建考勤表",
            rebuild_summary=rebuild_summary,
        )

    if len(linked_progress_user_ids) == 1:
        target_user_id = linked_progress_user_ids[0]
        user_id_index = indexes["用户ID"]
        linked_index = indexes[NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN]
        previous_user_id = _normalize_sheet_text(target_row[user_id_index])
        target_row[user_id_index] = target_user_id
        target_row[linked_index] = ";".join(user_id for user_id in linked_user_ids if user_id != target_user_id)
        _append_registration_detection_note(
            target_row,
            indexes,
            f"关联用户ID已有唯一课程数据，已提升为用户ID：{target_user_id}"
            f"{f'；原用户ID：{previous_user_id}' if previous_user_id else ''}",
        )
        rows[payload.row_index] = target_row
        next_document = _replace_document_data_rows(next_document, rows)
        rebuild_summary = _save_registration_identity_detection(
            session=session, document=document, attendance=attendance,
            next_document=next_document, current_user=current_user, workbook=workbook,
            workbook_id=workbook_id, source=independent_source, rebuild=True,
        )
        return NoteSheetRegistrationUserIdDetectionResponse(
            sheet=_serialize_note_sheet_action_detail(session, document, access, current_user),
            attendance_sheet=None,
            status="applied",
            applied=True,
            message="已将关联用户ID提升为用户ID并重建考勤表",
            target_user_id=target_user_id,
            applied_to="用户ID",
            rebuild_summary=rebuild_summary,
        )

    candidates = _build_registration_user_id_detection_candidates(row_map, progress)
    high_candidates = [candidate for candidate in candidates if candidate.confidence == "high"]
    applied = False
    applied_to: Literal["用户ID", "关联用户ID", ""] = ""
    target_user_id = ""
    status: Literal["applied", "review", "skipped", "error"] = "review"
    message = ""
    rebuild_summary: dict[str, Any] | None = None

    if len(high_candidates) == 1:
        candidate = high_candidates[0]
        target_user_id = candidate.user_id
        user_id_index = indexes["用户ID"]
        linked_index = indexes[NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN]
        previous_user_id = _normalize_sheet_text(target_row[user_id_index])
        if previous_user_id != target_user_id:
            if primary_has_progress:
                next_linked_user_ids = [
                    user_id
                    for user_id in linked_user_ids
                    if user_id and user_id != previous_user_id and user_id != target_user_id
                ]
                next_linked_user_ids.append(target_user_id)
                target_row[linked_index] = ";".join(dict.fromkeys(next_linked_user_ids))
                applied_to = "关联用户ID"
            else:
                target_row[user_id_index] = target_user_id
                target_row[linked_index] = ";".join(user_id for user_id in linked_user_ids if user_id != target_user_id)
                applied_to = "用户ID"
        else:
            applied_to = ""

        _append_registration_detection_note(
            target_row,
            indexes,
            f"已按唯一高置信候选写入{applied_to or '现有ID'}：{target_user_id}；"
            f"依据：{_format_registration_detection_candidate_summary([candidate])}"
            f"{f'；原用户ID：{previous_user_id}' if applied_to and previous_user_id else ''}",
        )
        applied = bool(applied_to)
        status = "applied"
        message = f"已写入{applied_to or '现有ID'}并重建考勤表"
    elif high_candidates:
        _append_registration_detection_note(
            target_row,
            indexes,
            f"发现多个高置信候选，未自动写入；请人工确认："
            f"{_format_registration_detection_candidate_summary(high_candidates)}",
        )
        message = "发现多个高置信候选，已写入参考信息"
    elif candidates:
        _append_registration_detection_note(
            target_row,
            indexes,
            f"仅找到姓名/昵称等中低置信候选，未自动写入；请人工确认："
            f"{_format_registration_detection_candidate_summary(candidates)}",
        )
        message = "候选证据不够明确，已写入参考信息"
    else:
        _append_registration_detection_note(
            target_row,
            indexes,
            "当前ID无课程数据，且未找到有课程数据的明确候选",
        )
        status = "skipped"
        message = "未找到可用候选，已写入参考信息"

    rows[payload.row_index] = target_row
    next_document = _replace_document_data_rows(next_document, rows)
    rebuild_summary = _save_registration_identity_detection(
        session=session, document=document, attendance=attendance,
        next_document=next_document, current_user=current_user, workbook=workbook,
        workbook_id=workbook_id, source=independent_source, rebuild=applied,
    )

    attendance_sheet: NoteSheetDetailResponse | None = None
    if applied:
        try:
            attendance_document, attendance_access, _ = _get_note_sheet_or_404(
                session,
                current_user,
                int(attendance.numeric_id or attendance.id),
                required_role="viewer",
                workbook_id=workbook_id,
            )
            attendance_sheet = _serialize_note_sheet_action_detail(
                session,
                attendance_document,
                attendance_access,
                current_user,
            )
        except HTTPException:
            attendance_sheet = None

    return NoteSheetRegistrationUserIdDetectionResponse(
        sheet=_serialize_note_sheet_action_detail(session, document, access, current_user),
        attendance_sheet=attendance_sheet,
        status=status,
        applied=applied,
        message=message,
        target_user_id=target_user_id,
        applied_to=applied_to,
        candidates=candidates,
        rebuild_summary=rebuild_summary,
    )


@router.post("/sheets/{sheet_id}/sort", response_model=NoteSheetDetailResponse)
def sort_note_sheet(
    sheet_id: int,
    payload: NoteSheetSortRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_source = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if payload.base_version is not None and int(payload.base_version) != int(document.version or 1):
        raise HTTPException(status_code=409, detail="表格版本已变化，请重新读取后再写入")
    current_document = _normalize_document_json(dict(document.document_json or {}))
    columns = list(current_document.get("columns") or [])
    if payload.column_index >= len(columns):
        raise HTTPException(status_code=400, detail="排序字段不存在")

    next_document = _sort_sheet_document_rows(
        current_document,
        column_index=payload.column_index,
        direction=payload.direction,
    )

    if independent_source is not None:
        _replace_independent_attendance_summary_document(
            document, independent_source, next_document,
            sheet_id=sheet_id, workbook_id=workbook_id,
        )
    elif current_document != next_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)

    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    paginate_enabled, page_size = _get_document_pagination_settings(next_document)
    if paginate_enabled:
        response_document, pagination = _build_paged_document(next_document, page=1, page_size=page_size)
    else:
        response_document = _normalize_document_json(next_document)
        pagination = None

    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            document_json=response_document,
            pagination=pagination,
            access=access,
        ),
    )


def _prepare_independent_monthly_response(session, document, access, current_user, *, target_date, course_types):
    from xlsln.kq5034.engine.monthly_courses import ensure_monthly_courses
    from xlsln.kq5034.engine.client import AttendanceVersionConflict
    from backend.core.attendance.workbook_registry import reconcile_monthly_course_registry
    try:
        result = ensure_monthly_courses(target_month=target_date, course_types=tuple(course_types),
                                        expected_summary_version=document.version)
    except AttendanceVersionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    reconcile_monthly_course_registry()
    source = _bind_independent_attendance_document(document, sheet_id=4, workbook_id=2)
    return NoteSheetAttendanceTemplateGenerationResponse(
        sheet=_build_attendance_template_detail_response(session, document, source["document_json"],
                                                        access=access, current_user=current_user),
        generated=[NoteSheetAttendanceTemplateActionItem(**x) for x in result["generated"]],
        skipped=[NoteSheetAttendanceTemplateActionItem(**x) for x in result["skipped"]],
    )


@router.post(
    "/sheets/{sheet_id}/attendance-summary/generate-next-month-templates",
    response_model=NoteSheetAttendanceTemplateGenerationResponse,
)
def generate_attendance_summary_next_month_templates(
    sheet_id: int,
    payload: NoteSheetAttendanceTemplateGenerationRequest = NoteSheetAttendanceTemplateGenerationRequest(),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    target_date = _get_attendance_template_target_date(payload)
    course_types = [kind for kind in ("觉观", "梵呗初阶") if kind not in payload.skip_course_types]
    return _prepare_independent_monthly_response(session, document, access, current_user,
                                                target_date=target_date, course_types=course_types)


@router.post(
    "/sheets/{sheet_id}/attendance-summary/generate-course-template",
    response_model=NoteSheetAttendanceTemplateGenerationResponse,
)
def generate_attendance_summary_course_template(
    sheet_id: int,
    payload: NoteSheetAttendanceCourseTemplateGenerationRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    current_document = _normalize_document_json(dict(document.document_json or {}))
    course_type = _resolve_attendance_course_template_type(current_document, payload)
    target_date = _get_attendance_course_template_target_date(
        course_type,
        payload,
        document_json=current_document,
    )
    if course_type in {"觉观", "梵呗初阶"}:
        return _prepare_independent_monthly_response(session, document, access, current_user,
                                                    target_date=target_date, course_types=[course_type])
    next_document, generated, skipped = _generate_attendance_course_templates(
        current_document,
        targets=[(course_type, target_date)],
    )
    next_document, materialized_count = _materialize_attendance_template_workbooks_for_targets(
        session,
        source_document_json=current_document,
        generated_document_json=next_document,
        generated=generated,
        targets=[(course_type, target_date)],
        owner_user_id=current_user.id,
    )

    if current_document != next_document:
        next_document = _persist_attendance_summary_mutation(
            session,
            document,
            independent_attendance,
            next_document,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
            current_user=current_user,
        )
    else:
        next_document = current_document

    return NoteSheetAttendanceTemplateGenerationResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        generated=generated,
        skipped=skipped,
    )


@router.post(
    "/sheets/{sheet_id}/attendance-summary/repair-cell-meta",
    response_model=NoteSheetAttendanceTemplateGenerationResponse,
)
def repair_attendance_summary_cell_meta(
    sheet_id: int,
    payload: NoteSheetAttendanceTemplateGenerationRequest = NoteSheetAttendanceTemplateGenerationRequest(),
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """修复因插入课程模板导致的 cell_meta/entity_rows 行错位。"""
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    current_document = _normalize_document_json(dict(document.document_json or {}))
    next_document, repaired = _repair_attendance_summary_cell_meta(current_document)

    if repaired:
        next_document = _persist_attendance_summary_mutation(
            session,
            document,
            independent_attendance,
            next_document,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
            current_user=current_user,
        )
    else:
        next_document = current_document

    return NoteSheetAttendanceTemplateGenerationResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        generated=[],
        skipped=[],
    )


@router.get(
    "/sheets/{sheet_id}/attendance-summary/course-script-statuses",
    response_model=NoteSheetAttendanceCourseScriptStatusesResponse,
)
def list_attendance_summary_course_script_statuses(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    return NoteSheetAttendanceCourseScriptStatusesResponse(
        statuses=_list_attendance_course_script_statuses(current_document),
    )


@router.post(
    "/sheets/{sheet_id}/attendance-summary/generate-course-script",
    response_model=NoteSheetAttendanceCourseScriptGenerationResponse,
)
def generate_attendance_summary_course_script(
    sheet_id: int,
    payload: NoteSheetAttendanceCourseScriptGenerationRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    return _generate_attendance_course_script(current_document, row_index=payload.row_index)


@router.post(
    "/sheets/{sheet_id}/attendance-summary/organize-course-scripts",
    response_model=NoteSheetAttendanceCourseScriptOrganizeResponse,
)
def organize_attendance_summary_course_scripts(
    sheet_id: int,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    return _organize_attendance_course_scripts(current_document)


@router.post(
    "/sheets/{sheet_id}/attendance-summary/update-link-counts",
    response_model=NoteSheetAttendanceLinkCountUpdateResponse,
)
def update_attendance_summary_link_counts(
    sheet_id: int,
    payload: NoteSheetAttendanceLinkCountUpdateRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    current_document = _normalize_document_json(dict(document.document_json or {}))
    next_document, updated, skipped = _update_attendance_link_counts(
        session,
        current_document,
        field_key=payload.field_key,
        row_index=payload.row_index,
    )

    if current_document != next_document:
        next_document = _persist_attendance_summary_mutation(
            session,
            document,
            independent_attendance,
            next_document,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
            current_user=current_user,
        )
    else:
        next_document = current_document

    return NoteSheetAttendanceLinkCountUpdateResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        updated=updated,
        skipped=skipped,
    )


@router.post(
    "/sheets/{sheet_id}/attendance-summary/set-completed",
    response_model=NoteSheetAttendanceCompletionResponse,
)
def set_attendance_summary_row_completed(
    sheet_id: int,
    payload: NoteSheetAttendanceCompletionRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    completion_date = _parse_attendance_date_text(payload.completion_date) if payload.completion_date else date.today()
    if completion_date is None:
        raise HTTPException(status_code=400, detail="completion_date 格式不正确")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    next_document, next_row_index = _set_attendance_summary_row_completed(
        current_document,
        row_index=payload.row_index,
        completion_date=completion_date,
    )

    if current_document != next_document:
        next_document = _persist_attendance_summary_mutation(
            session,
            document,
            independent_attendance,
            next_document,
            sheet_id=sheet_id,
            workbook_id=workbook_id,
            current_user=current_user,
        )
    else:
        next_document = current_document

    return NoteSheetAttendanceCompletionResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        row_index=next_row_index,
    )


@router.post(
    "/sheets/{sheet_id}/attendance-summary/reopen-completed",
    response_model=NoteSheetAttendanceReopenResponse,
)
def reopen_attendance_summary_row(
    sheet_id: int,
    payload: NoteSheetAttendanceReopenRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """Reopen one prematurely completed course for its final collection and report.

    Requires the current version, the exact row and the course's online-sheet
    name, so a concurrent edit or a different course cannot be reopened. The
    previous completion node is returned for the audit trail. Idempotent
    retries fail with 409 once the row is active again.
    """
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    independent_attendance = _bind_independent_attendance_document(
        document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not _is_attendance_summary_document(session, document):
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能")
    _check_sheet_base_version(document, payload.base_version)

    current_document = _normalize_document_json(dict(document.document_json or {}))
    columns = _normalize_document_columns(current_document)
    rows = _extract_document_rows(current_document)
    completed_index = _find_attendance_column_index(columns, "completed_date")
    online_index = _find_column_index(columns, "在线考勤表")
    if completed_index is None or online_index is None or payload.row_index >= len(rows):
        raise HTTPException(status_code=400, detail="课程行不存在")
    row = _normalize_sheet_row(rows[payload.row_index], len(columns))
    if _normalize_sheet_text(row[online_index]) != payload.expected_online_sheet.strip():
        raise HTTPException(status_code=409, detail="课程行身份已变化，请重新读取")
    previous_completion = _normalize_sheet_text(row[completed_index])
    if not previous_completion:
        raise HTTPException(status_code=409, detail="该课程尚未完结，无需撤销")

    next_document, next_row_index = _reopen_attendance_summary_row(current_document, row_index=payload.row_index)
    next_document = _persist_attendance_summary_mutation(
        session,
        document,
        independent_attendance,
        next_document,
        sheet_id=sheet_id,
        workbook_id=workbook_id,
        current_user=current_user,
    )
    return NoteSheetAttendanceReopenResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        row_index=next_row_index,
        previous_completion=previous_completion,
    )


@router.post(
    "/sheets/{sheet_id}/attendance/video-revision",
    response_model=NoteSheetAttendanceVideoRevisionResponse,
)
def revise_attendance_video_progress(
    sheet_id: int,
    payload: NoteSheetAttendanceVideoRevisionRequest,
    workbook_id: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, access, _workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    if current_user is None:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有该资源权限")
    independent = _bind_independent_attendance_document(
        document, sheet_id=sheet_id, workbook_id=workbook_id,
    )
    if independent is not None:
        from types import SimpleNamespace
        from xlsln.kq5034.engine.client import (
            AttendanceVersionConflict, AttendanceStorageError, LocalAttendanceSheetClient,
        )

        client = LocalAttendanceSheetClient()
        try:
            recalculation = client.revise_attendance_video_progress(
                attendance_sheet_id=sheet_id,
                cells=[cell.model_dump() for cell in payload.cells],
                revision_label=payload.revision_label.strip(),
                expected_version=payload.base_version,
            )
            source = client.get_document(SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id))
        except AttendanceVersionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except AttendanceStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return NoteSheetAttendanceVideoRevisionResponse(
            sheet=NoteSheetDetailResponse.model_validate(_build_independent_attendance_detail_payload(
                session, document, source, access=access, workbook=_workbook, current_user=current_user,
            )),
            revision_label=payload.revision_label.strip(),
            updated_count=int(recalculation.get("revision_target_count") or 0),
            recalculation=recalculation,
        )
    _check_sheet_base_version(document, payload.base_version)

    revision_label = payload.revision_label.strip()
    if not revision_label:
        raise HTTPException(status_code=400, detail="修订类型不能为空")

    try:
        from backend.core.attendance.nianzhu_course_sheets import apply_nianzhu_attendance_video_revision

        recalculation = apply_nianzhu_attendance_video_revision(
            session,
            attendance_sheet_id=int(document.numeric_id or sheet_id),
            cells=[cell.model_dump() for cell in payload.cells],
            revision_label=revision_label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail="当前工作表没有这个定制功能") from exc

    document.updated_by_user_id = current_user.id
    document.updated_at = time.time()
    session.add(document)
    session.commit()
    session.refresh(document)

    next_document = _normalize_document_json(dict(document.document_json or {}))
    return NoteSheetAttendanceVideoRevisionResponse(
        sheet=_build_attendance_template_detail_response(
            session,
            document,
            next_document,
            access=access,
            current_user=current_user,
        ),
        revision_label=revision_label,
        updated_count=int(recalculation.get("revision_target_count") or 0),
        recalculation=recalculation,
    )


@router.delete("/sheets/{sheet_id}")
def delete_note_sheet(
    sheet_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    document, _access, _workbook = _get_note_sheet_or_404(session, current_user, sheet_id, required_role="manager")
    now = time.time()
    document.deleted_at = now
    document.deleted_by_user_id = current_user.id
    document.updated_by_user_id = current_user.id
    document.updated_at = now
    document.version = max(int(document.version or 1), 1) + 1
    session.add(document)
    session.commit()
    session.refresh(document)
    _broadcast_sheet_resource_update(document)
    return {"ok": True}


@router.post("/sheets/{sheet_id}/restore", response_model=NoteSheetDetailResponse)
def restore_note_sheet(
    sheet_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    document = _get_sheet_by_numeric_id_or_404(session, sheet_id, include_deleted=True)
    access = _resolve_sheet_resource_access(session, document, current_user)
    _require_resource_access(access, "manager")
    if document.deleted_at:
        now = time.time()
        document.deleted_at = None
        document.deleted_by_user_id = None
        document.updated_by_user_id = current_user.id
        document.updated_at = now
        document.version = max(int(document.version or 1), 1) + 1
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)

    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            access=_resolve_sheet_resource_access(session, document, current_user),
        ),
    )


@router.get("/workbooks", response_model=list[WorkbookSummaryResponse])
def list_workbooks(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)

    if current_user.is_superuser:
        candidate_workbooks = session.exec(select(WorkbookDocument).where(_active_workbook_condition())).all()
    else:
        owned_workbooks = session.exec(
            select(WorkbookDocument).where(WorkbookDocument.owner_user_id == current_user.id)
            .where(_active_workbook_condition())
        ).all()
        subject_keys = _current_user_subject_keys(current_user)
        grants = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == RESOURCE_TYPE_WORKBOOK)
            .where(ResourceAccessGrant.subject_key.in_(subject_keys))
        ).all()
        granted_workbook_ids = sorted({int(grant.resource_id) for grant in grants if str(grant.resource_id).isdigit()})
        granted_workbooks = session.exec(
            select(WorkbookDocument)
            .where(WorkbookDocument.numeric_id.in_(granted_workbook_ids))
            .where(_active_workbook_condition())
        ).all() if granted_workbook_ids else []
        workbook_map = {workbook.id: workbook for workbook in [*owned_workbooks, *granted_workbooks]}
        candidate_workbooks = list(workbook_map.values())

    workbook_access_items = [
        (workbook, _resolve_workbook_resource_access(session, workbook, current_user))
        for workbook in candidate_workbooks
    ]
    workbook_access_items = [
        (workbook, access)
        for workbook, access in workbook_access_items
        if access.capabilities.can_read
    ]
    workbook_access_items.sort(
        key=lambda item: (float(item[0].updated_at or 0.0), float(item[0].created_at or 0.0)),
        reverse=True,
    )

    if not workbook_access_items:
        return []

    workbook_refs = [ref for workbook, _access in workbook_access_items for ref in workbook_ref_aliases(workbook)]
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_refs))
    ).all()
    counts: dict[str, int] = {}
    workbook_ref_map = {
        ref: workbook
        for workbook, _access in workbook_access_items
        for ref in workbook_ref_aliases(workbook)
    }
    linked_sheet_map = _load_sheet_summaries_by_refs(session, [link.sheet_id for link in links])
    for link in links:
        workbook = workbook_ref_map.get(str(link.workbook_id))
        if workbook is None or linked_sheet_map.get(str(link.sheet_id)) is None:
            continue
        workbook_key = str(workbook.id)
        counts[workbook_key] = counts.get(workbook_key, 0) + 1

    return [
        WorkbookSummaryResponse.model_validate(
            _serialize_workbook_summary(
                workbook,
                sheet_count=counts.get(str(workbook.id), 0),
                access=access,
            ),
        )
        for workbook, access in workbook_access_items
    ]


@router.post("/workbooks", response_model=WorkbookDetailResponse)
def create_workbook(
    payload: WorkbookCreateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    now = time.time()
    workbook_identity = allocate_new_workbook_identity(session)
    workbook = WorkbookDocument(
        id=workbook_identity.primary_id,
        numeric_id=workbook_identity.numeric_id,
        legacy_id=workbook_identity.legacy_id,
        title=_normalize_title(payload.title, default_value="未命名工作簿"),
        owner_user_id=current_user.id,
        created_by_user_id=current_user.id,
        updated_by_user_id=current_user.id,
        created_at=now,
        updated_at=now,
    )
    session.add(workbook)
    session.flush()
    _ensure_workbook_identity(session, workbook)
    session.commit()
    session.refresh(workbook)
    access = _resolve_workbook_resource_access(session, workbook, current_user)
    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


@router.get("/workbooks/{workbook_id}", response_model=WorkbookDetailResponse)
def get_workbook(
    workbook_id: int,
    response: Response,
    x_codeyun_boot_perf: str | None = Header(default=None, alias="X-CodeYun-BootPerf"),
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    timings: list[tuple[str, float]] | None = [] if x_codeyun_boot_perf else None
    checkpoint = time.perf_counter()
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="viewer")
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve")
    result = WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(
            session,
            workbook,
            current_user=current_user,
            access=access,
            timings=timings,
        ),
    )
    _record_note_sheet_timing(timings, checkpoint, "payload_total")
    if timings is not None:
        response.headers["Server-Timing"] = _format_note_sheet_server_timing(timings)
    return result


@router.post(
    "/workbooks/{workbook_id}/attendance-activate",
    response_model=AttendanceCourseWorkbookActivationResponse,
)
def activate_attendance_course_workbook(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Activate a complete six-sheet course workbook in attendance storage."""

    workbook, _access = _get_workbook_or_404(
        session,
        current_user,
        workbook_id,
        required_role="editor",
    )
    session.flush()
    result = _activate_attendance_course_workbook(session, workbook)
    return AttendanceCourseWorkbookActivationResponse.model_validate(result)


@router.get("/workbooks/{workbook_id}/export")
def export_workbook(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    workbook, workbook_access = _get_workbook_or_404(
        session,
        current_user,
        workbook_id,
        required_role="viewer",
    )
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links])
    export_sheets: list[tuple[NoteSheetTableResponse, dict[str, Any]]] = []
    exported_sheet_ids: set[str] = set()
    for link in links:
        document = sheet_map.get(str(link.sheet_id))
        if document is None or str(document.id) in exported_sheet_ids:
            continue
        sheet_access = _resolve_sheet_resource_access(
            session,
            document,
            current_user,
            workbook=workbook,
            workbook_access=workbook_access,
        )
        if not sheet_access.capabilities.can_read:
            continue
        exported_sheet_ids.add(str(document.id))
        export_sheets.append((
            _build_note_sheet_table_response(
                document,
                workbook=workbook,
                include_grid=True,
                value_mode="text",
                defined_names=_defined_names_for_formula(session, document, workbook),
            ),
            dict(document.document_json or {}),
        ))

    raw_bytes = _build_workbook_export_bytes(export_sheets)
    filename = _workbook_export_filename(workbook)
    return StreamingResponse(
        io.BytesIO(raw_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@router.post("/workbooks/{workbook_id}/restore", response_model=WorkbookDetailResponse)
def restore_workbook(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook = _get_workbook_by_numeric_id_or_404(session, workbook_id, include_deleted=True)
    access = _resolve_workbook_resource_access(session, workbook, current_user)
    _require_resource_access(access, "manager")
    now = time.time()
    changed = False
    if workbook.deleted_at:
        workbook.deleted_at = None
        workbook.deleted_by_user_id = None
        workbook.updated_by_user_id = current_user.id
        workbook.updated_at = now
        session.add(workbook)
        changed = True

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
    ).all()
    sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links], include_deleted=True)
    restored_sheet_ids: set[str] = set()
    for sheet in {str(sheet.id): sheet for sheet in sheet_map.values()}.values():
        if not sheet.deleted_at or str(sheet.id) in restored_sheet_ids:
            continue
        restored_sheet_ids.add(str(sheet.id))
        sheet.deleted_at = None
        sheet.deleted_by_user_id = None
        sheet.updated_by_user_id = current_user.id
        sheet.updated_at = now
        session.add(sheet)
        changed = True

    if changed:
        session.commit()
        session.refresh(workbook)

    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(
            session,
            workbook,
            current_user=current_user,
            access=_resolve_workbook_resource_access(session, workbook, current_user),
        ),
    )


@router.put("/workbooks/{workbook_id}", response_model=WorkbookDetailResponse)
def update_workbook(
    workbook_id: int,
    payload: WorkbookUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    next_title = _normalize_title(payload.title, default_value=workbook.title or "未命名工作簿")
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient, AttendanceStorageError
    attendance_client = LocalAttendanceSheetClient()
    try:
        attendance_title = attendance_client.get_workbook_document(workbook_id)["title"]
    except AttendanceStorageError:
        attendance_title = None
    # Attendance owns the workbook title too; reconcile it even when the shell
    # already carries the target name so an earlier drift is repaired.
    if attendance_title is not None and attendance_title != next_title:
        try:
            attendance_client.rename_workbook(workbook_id, next_title, expected_title=attendance_title)
        except AttendanceStorageError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    if workbook.title != next_title:
        workbook.title = next_title
        workbook.updated_by_user_id = current_user.id
        workbook.updated_at = time.time()
        session.add(workbook)
        session.commit()
        session.refresh(workbook)

    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


def _independent_workbook_names(
    *, session: Session, current_user: User | None, workbook_id: int,
    payload: NoteSheetDefinedNamesUpdateRequest | None = None,
) -> NoteSheetDefinedNamesResponse | None:
    from types import SimpleNamespace
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient, AttendanceStorageError, AttendanceVersionConflict
    client = LocalAttendanceSheetClient()
    try:
        book = client.get_workbook_document(workbook_id)
    except AttendanceStorageError:
        return None
    if payload is not None:
        for item in payload.worksheets:
            _, access, _ = _get_note_sheet_or_404(
                session, current_user, item.sheet_id, required_role="editor", workbook_id=workbook_id,
            )
            if not access.capabilities.can_edit_config:
                raise HTTPException(status_code=403, detail="没有修改工作表名称配置的权限")
        try:
            book = client.update_workbook_defined_names(
                workbook_id=workbook_id, names=[item.model_dump() for item in payload.names],
                worksheets=[item.model_dump() for item in payload.worksheets],
            )
        except AttendanceVersionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except AttendanceStorageError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    worksheets = []
    for item in book["sheets"]:
        try:
            _get_note_sheet_or_404(session, current_user, item["id"], required_role="viewer", workbook_id=workbook_id)
        except HTTPException as exc:
            if exc.status_code in {403, 404}:
                continue
            raise
        detail = client.get_document(SimpleNamespace(sheet_id=item["id"], workbook_id=workbook_id))
        worksheets.append(dict(sheet_id=item["id"], sheet_title=item["title"], sheet_version=detail["version"],
                               names=detail["defined_names_context"]["worksheet"]))
    return NoteSheetDefinedNamesResponse(workbook_id=workbook_id, workbook=book["defined_names"],
                                         worksheets=worksheets, effective=book["defined_names"])


@router.get("/workbooks/{workbook_id}/defined-names", response_model=NoteSheetDefinedNamesResponse)
def get_workbook_defined_names_endpoint(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    workbook, _access = _get_workbook_or_404(session, current_user, workbook_id, required_role="viewer")
    independent = _independent_workbook_names(session=session, current_user=current_user, workbook_id=workbook_id)
    if independent is not None:
        return independent
    names = _get_workbook_defined_names(session, workbook)
    worksheets = _list_workbook_defined_name_worksheets(session, workbook, current_user)
    return NoteSheetDefinedNamesResponse(
        workbook_id=_require_workbook_numeric_id(workbook),
        workbook=names,
        worksheets=worksheets,
        effective=names,
    )


@router.put("/workbooks/{workbook_id}/defined-names", response_model=NoteSheetDefinedNamesResponse)
def update_workbook_defined_names_endpoint(
    workbook_id: int,
    payload: NoteSheetDefinedNamesUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    workbook, _access = _get_workbook_or_404(session, current_user, workbook_id, required_role="editor")
    independent = _independent_workbook_names(
        session=session, current_user=current_user, workbook_id=workbook_id, payload=payload,
    )
    if independent is not None:
        return independent
    names = _normalize_defined_names(payload.names, scope="workbook", strict=True)
    _set_workbook_defined_names(session, workbook, names)
    updated_documents: list[SheetDocument] = []

    if payload.worksheets:
        links = session.exec(
            select(WorkbookSheetLink)
            .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
            .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
        ).all()
        sheet_ids = [link.sheet_id for link in links]
        sheet_map = load_sheets_by_refs(session, sheet_ids)
        workbook_sheets_by_numeric_id: dict[int, SheetDocument] = {}
        for link in links:
            document = sheet_map.get(str(link.sheet_id))
            if document is None:
                continue
            workbook_sheets_by_numeric_id.setdefault(_require_sheet_numeric_id(document), document)

        seen_payload_sheet_ids: set[int] = set()
        for worksheet_payload in payload.worksheets:
            payload_sheet_id = int(worksheet_payload.sheet_id)
            if payload_sheet_id in seen_payload_sheet_ids:
                raise HTTPException(status_code=400, detail=f"工作表作用域重复: {payload_sheet_id}")
            seen_payload_sheet_ids.add(payload_sheet_id)
            document = workbook_sheets_by_numeric_id.get(payload_sheet_id)
            if document is None:
                raise HTTPException(status_code=404, detail=f"工作簿中不存在该工作表: {payload_sheet_id}")
            sheet_access = _resolve_sheet_resource_access(session, document, current_user, workbook=workbook)
            if not sheet_access.capabilities.can_edit_config:
                raise HTTPException(status_code=403, detail=f"没有权限修改工作表: {document.title or payload_sheet_id}")
            if (
                worksheet_payload.sheet_version is not None
                and int(worksheet_payload.sheet_version) != int(document.version or 1)
            ):
                raise HTTPException(status_code=409, detail=f"工作表版本已变化，请重新读取后再写入: {document.title or payload_sheet_id}")

            current_document = dict(document.document_json or {})
            next_document = _replace_sheet_defined_names(current_document, worksheet_payload.names)
            if next_document != current_document:
                document.document_json = next_document
                document.version = max(int(document.version or 1), 1) + 1
                document.updated_by_user_id = current_user.id
                document.updated_at = time.time()
                session.add(document)
                updated_documents.append(document)

    workbook.updated_by_user_id = current_user.id
    workbook.updated_at = time.time()
    session.add(workbook)
    session.commit()
    session.refresh(workbook)
    for document in updated_documents:
        session.refresh(document)
        _broadcast_sheet_resource_update(document)
    stored_names = _get_workbook_defined_names(session, workbook)
    worksheets = _list_workbook_defined_name_worksheets(session, workbook, current_user)
    return NoteSheetDefinedNamesResponse(
        workbook_id=_require_workbook_numeric_id(workbook),
        workbook=stored_names,
        worksheets=worksheets,
        effective=stored_names,
    )


@router.get("/workbooks/{workbook_id}/access", response_model=NoteSheetResourceAccessResponse)
def get_workbook_access(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    return _build_resource_access_response(
        session,
        resource_type=RESOURCE_TYPE_WORKBOOK,
        numeric_id=_require_workbook_numeric_id(workbook),
        resource_id=_workbook_resource_id(workbook),
        access=access,
    )


@router.put("/workbooks/{workbook_id}/access", response_model=NoteSheetResourceAccessResponse)
def update_workbook_access(
    workbook_id: int,
    payload: NoteSheetResourceAccessUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    workbook, _access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    _save_resource_access_grants(
        session,
        resource_type=RESOURCE_TYPE_WORKBOOK,
        resource_id=_workbook_resource_id(workbook),
        payload=payload,
        current_user=current_user,
    )
    session.commit()
    access = _resolve_workbook_resource_access(session, workbook, current_user)
    return _build_resource_access_response(
        session,
        resource_type=RESOURCE_TYPE_WORKBOOK,
        numeric_id=_require_workbook_numeric_id(workbook),
        resource_id=_workbook_resource_id(workbook),
        access=access,
    )


@router.post("/workbooks/{workbook_id}/save-as", response_model=WorkbookDetailResponse)
def save_as_workbook(
    workbook_id: int,
    payload: WorkbookSaveAsRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    source_workbook, _source_access = _get_workbook_or_404(
        session,
        current_user,
        workbook_id,
        required_role="viewer",
    )
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(source_workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    source_sheet_ids = [link.sheet_id for link in links]
    source_sheet_map = load_sheets_by_refs(session, source_sheet_ids)
    target_owner_key = next(
        (
            _normalize_sheet_text(sheet.owner_key)
            for sheet in source_sheet_map.values()
            if sheet is not None
            and _normalize_sheet_text(sheet.owner_type) == "course_workbook"
            and _normalize_sheet_text(sheet.owner_key)
        ),
        "",
    )

    now = time.time()
    workbook_identity = allocate_new_workbook_identity(session)
    workbook = WorkbookDocument(
        id=workbook_identity.primary_id,
        numeric_id=workbook_identity.numeric_id,
        legacy_id=workbook_identity.legacy_id,
        title=_normalize_title(payload.title, default_value="未命名工作簿"),
        owner_user_id=current_user.id,
        created_by_user_id=current_user.id,
        updated_by_user_id=current_user.id,
        created_at=now,
        updated_at=now,
    )
    session.add(workbook)
    session.flush()
    _ensure_workbook_identity(session, workbook)
    _set_workbook_defined_names(
        session,
        workbook,
        _adapt_course_template_workbook_defined_names(
            _get_workbook_defined_names(session, source_workbook),
            target_title=workbook.title,
            target_owner_key=target_owner_key,
        ),
    )

    for link in links:
        source_sheet = source_sheet_map.get(str(link.sheet_id))
        if source_sheet is None:
            continue

        document_identity = allocate_new_sheet_identity(session)
        document = SheetDocument(
            id=document_identity.primary_id,
            numeric_id=document_identity.numeric_id,
            legacy_id=document_identity.legacy_id,
            scope=source_sheet.scope,
            owner_type=source_sheet.owner_type,
            owner_key=source_sheet.owner_key,
            sheet_key="pending",
            title=source_sheet.title,
            engine=source_sheet.engine,
            document_json=_clone_sheet_document_json(
                dict(source_sheet.document_json or {}),
                mode=payload.mode,
            ),
            version=1,
            owner_user_id=current_user.id,
            created_by_user_id=current_user.id,
            updated_by_user_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
        session.add(document)
        session.flush()
        document.sheet_key = str(_require_sheet_numeric_id(document))
        session.add(document)
        ensure_attendance_sheet_anonymous_viewer(session, document)
        session.add(
            WorkbookSheetLink(
                workbook_id=_workbook_link_ref(workbook),
                sheet_id=_sheet_link_ref(document),
                order_index=link.order_index,
                created_at=now,
            ),
        )

    session.commit()
    session.refresh(workbook)
    access = _resolve_workbook_resource_access(session, workbook, current_user)
    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


@router.post("/workbooks/{workbook_id}/sheets", response_model=WorkbookDetailResponse)
def attach_sheet_to_workbook(
    workbook_id: int,
    payload: WorkbookAttachSheetRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    document, _sheet_access, _ = _get_note_sheet_or_404(session, current_user, payload.sheet_id, required_role="manager")

    existing = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
    ).first()

    if existing is None:
        session.add(
            WorkbookSheetLink(
                workbook_id=_workbook_link_ref(workbook),
                sheet_id=_sheet_link_ref(document),
                order_index=_get_next_workbook_link_order(session, _workbook_link_ref(workbook)),
            ),
        )
        workbook.updated_by_user_id = current_user.id
        workbook.updated_at = time.time()
        session.add(workbook)
        session.commit()
        session.refresh(workbook)

    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


@router.post("/workbooks/{workbook_id}/sheets/reorder", response_model=WorkbookDetailResponse)
def reorder_workbook_sheets(
    workbook_id: int,
    payload: WorkbookReorderSheetsRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="editor")
    requested_numeric_ids = [int(sheet_id) for sheet_id in payload.sheet_ids]
    if not requested_numeric_ids:
        raise HTTPException(status_code=400, detail="工作表顺序不能为空")
    if any(sheet_id <= 0 for sheet_id in requested_numeric_ids):
        raise HTTPException(status_code=400, detail="工作表编号无效")
    if len(set(requested_numeric_ids)) != len(requested_numeric_ids):
        raise HTTPException(status_code=400, detail="工作表顺序包含重复项")

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    if not links:
        return WorkbookDetailResponse.model_validate(
            _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
        )

    linked_sheet_ids = [link.sheet_id for link in links]
    sheet_ref_map = load_sheets_by_refs(session, linked_sheet_ids)
    sheets = list({str(sheet.id): sheet for sheet in sheet_ref_map.values()}.values())
    sheet_by_numeric_id = {
        int(sheet.numeric_id): sheet
        for sheet in sheets
        if sheet.numeric_id is not None
    }
    link_by_sheet_id: dict[str, WorkbookSheetLink] = {}
    for link in links:
        sheet = sheet_ref_map.get(str(link.sheet_id))
        if sheet is not None:
            link_by_sheet_id[str(sheet.id)] = link

    requested_sheet_ids: list[str] = []
    for numeric_id in requested_numeric_ids:
        sheet = sheet_by_numeric_id.get(numeric_id)
        if sheet is None or sheet.id not in link_by_sheet_id:
            raise HTTPException(status_code=400, detail="工作表不在当前工作簿中")
        sheet_access = _resolve_sheet_resource_access(session, sheet, current_user, workbook=workbook)
        if not sheet_access.capabilities.can_read:
            raise HTTPException(status_code=403, detail="没有该工作表权限")
        requested_sheet_ids.append(sheet.id)

    requested_sheet_id_set = set(requested_sheet_ids)
    requested_links = [link_by_sheet_id[sheet_id] for sheet_id in requested_sheet_ids]
    requested_link_iter = iter(requested_links)
    next_links: list[WorkbookSheetLink] = []
    for link in links:
        linked_sheet = sheet_ref_map.get(str(link.sheet_id))
        linked_sheet_id = str(linked_sheet.id) if linked_sheet is not None else str(link.sheet_id)
        if linked_sheet_id in requested_sheet_id_set:
            next_links.append(next(requested_link_iter))
        else:
            next_links.append(link)

    now = time.time()
    for index, link in enumerate(next_links, start=1):
        next_order_index = index * 10
        if link.order_index != next_order_index:
            link.order_index = next_order_index
            session.add(link)
    workbook.updated_by_user_id = current_user.id
    workbook.updated_at = now
    session.add(workbook)
    session.commit()
    session.refresh(workbook)

    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


@router.delete("/workbooks/{workbook_id}/sheets/{sheet_id}", response_model=WorkbookDetailResponse)
def remove_sheet_from_workbook(
    workbook_id: int,
    sheet_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    document, _sheet_access, _ = _get_note_sheet_or_404(session, current_user, sheet_id, required_role="manager")

    link = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
    ).first()
    if link is not None:
        session.delete(link)
        workbook.updated_by_user_id = current_user.id
        workbook.updated_at = time.time()
        session.add(workbook)
        session.commit()
        session.refresh(workbook)

    return WorkbookDetailResponse.model_validate(
        _serialize_workbook_detail(session, workbook, current_user=current_user, access=access),
    )


@router.post("/workbooks/{workbook_id}/unpack")
def unpack_workbook(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, _access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    session.exec(delete(WorkbookSheetLink).where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook))))
    _delete_resource_access_grants(
        session,
        resource_type=RESOURCE_TYPE_WORKBOOK,
        resource_ids=[_workbook_resource_id(workbook)],
    )
    session.delete(workbook)
    session.commit()
    return {"ok": True}


@router.delete("/workbooks/{workbook_id}")
def delete_workbook(
    workbook_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _require_note_sheets_feature(session, current_user)
    workbook, _access = _get_workbook_or_404(session, current_user, workbook_id, required_role="manager")
    # 独立考勤先摘除调度并软删除权威工作簿；外壳删除失败可安全重试。
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient, AttendanceStorageError
    try:
        LocalAttendanceSheetClient().delete_course_workbook(workbook_id, expected_title=workbook.title)
    except AttendanceStorageError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    links = session.exec(
        select(WorkbookSheetLink).where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
    ).all()
    sheet_ids = sorted({link.sheet_id for link in links})
    owned_sheet_ids = _get_sheet_ids_owned_only_by_workbook(
        session,
        workbook_id=_workbook_link_ref(workbook),
        sheet_ids=sheet_ids,
    )
    sheets = list({str(sheet.id): sheet for sheet in load_sheets_by_refs(session, owned_sheet_ids).values()}.values()) if owned_sheet_ids else []

    now = time.time()
    for sheet in sheets:
        sheet.deleted_at = now
        sheet.deleted_by_user_id = current_user.id
        sheet.updated_by_user_id = current_user.id
        sheet.updated_at = now
        session.add(sheet)
    workbook.deleted_at = now
    workbook.deleted_by_user_id = current_user.id
    workbook.updated_by_user_id = current_user.id
    workbook.updated_at = now
    session.add(workbook)
    session.commit()
    return {"ok": True}

