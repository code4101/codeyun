from __future__ import annotations


def run_video_study_import(context, payload):
    from backend.core.video.bilibili_import import import_bilibili_study
    return import_bilibili_study(payload['video_id'], parent=payload.get('parent'),
                                 progress=lambda message: context.heartbeat(message=message))


def run_video_study_batch_import(context, payload):
    from backend.core.video.bilibili_catalog import BilibiliImportScope, import_bilibili_scope
    return import_bilibili_scope(BilibiliImportScope.model_validate(payload),
                                progress=lambda message: context.heartbeat(message=message))


def run_video_study_subscriptions(context, payload):
    from backend.core.video.subscriptions import check_subscriptions
    return check_subscriptions(progress=lambda message: context.heartbeat(message=message))


def run_video_study_punctuation(context, payload):
    from backend.core.video.punctuation import restore_subtitle_punctuation
    return restore_subtitle_punctuation(payload['video_id'],
        progress=lambda message: context.heartbeat(message=message))


def run_video_study_punctuation_library(context, payload):
    from backend.core.video.punctuation import restore_library_punctuation
    return restore_library_punctuation(progress=lambda message: context.heartbeat(message=message))
from pathlib import Path

import os
from dataclasses import asdict, is_dataclass
from typing import Any

from backend.core.ai.providers.origincoder_balance import ORIGINCODER_BALANCE_JOB_TYPE
from backend.core.jobs.local_runtime import (
    LocalJobCancelledError,
    LocalJobContext,
    LocalJobSpec,
    register_local_job,
)
from backend.core.jobs.resource_keys import device_media_list_resource_key
from backend.core.resources.sealed_docs import SEALED_DOCS_CLEANUP_JOB_TYPE
from backend.core.video.bilibili_catalog import BATCH_JOB as VIDEO_STUDY_BATCH_JOB


def run_storage_relocation(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.maintenance.storage_migration import run_storage_migration
    return run_storage_migration(context, payload)


register_local_job(LocalJobSpec(
    job_type='storage.relocate', title='数据目录迁移', handler=run_storage_relocation,
    resource_key='resource:storage-relocation', user_submittable=False,
))


def run_system_health_check(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    """Prove that a whitelisted job can execute without a running web process."""

    context.raise_if_cancelled()
    context.heartbeat(stage="health-check", message="独立 Worker 运行正常")
    return {"ok": True, "worker_pid": os.getpid(), "echo": payload.get("echo")}


register_local_job(
    LocalJobSpec(
        job_type="system.health-check",
        title="本地任务执行层健康检查",
        handler=run_system_health_check,
        resource_key="system:local-job-health-check",
        user_submittable=True,
    )
)


def run_device_media_list(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.devices.media_service import run_device_media_list_local_job

    context.raise_if_cancelled()
    context.heartbeat(stage="device-media-list", message="正在扫描设备媒体文件")
    return run_device_media_list_local_job(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="device.media-list",
        title="设备媒体列表扫描",
        handler=run_device_media_list,
        resource_key=device_media_list_resource_key,
        user_submittable=False,
    )
)


def run_filesystem_media_list(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.resources.filesystem_media import run_filesystem_media_list_local_job

    context.raise_if_cancelled()
    context.heartbeat(stage="filesystem-media-list", message="正在扫描本机媒体文件")
    return run_filesystem_media_list_local_job(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="filesystem.media-list",
        title="本机媒体列表扫描",
        handler=run_filesystem_media_list,
        resource_key=lambda payload: "resource:filesystem-media-list:"
        + str((payload.get("metadata") or {}).get("absolute_path") or (payload.get("metadata") or {}).get("root") or "default"),
        user_submittable=False,
    )
)


def run_pdf_display_title_generation(
    context: LocalJobContext,
    payload: dict[str, Any],
) -> dict[str, Any]:
    from backend.core.library.pdf_titles import run_pdf_title_generation
    from backend.db import engine

    pdf_ids = [int(item) for item in payload.get("pdf_ids") or [] if int(item) > 0]
    if not pdf_ids:
        raise ValueError("PDF 标题生成缺少文档 ID。")
    context.raise_if_cancelled()
    context.heartbeat(stage="pdf-display-titles", message=f"正在生成 {len(pdf_ids)} 份 PDF 标题")
    run_pdf_title_generation(engine, pdf_ids)
    return {"pdf_ids": pdf_ids, "processed_count": len(pdf_ids)}


register_local_job(
    LocalJobSpec(
        job_type="pdf.display-title-generation",
        title="PDF 展示标题生成",
        handler=run_pdf_display_title_generation,
        resource_key="resource:pdf-title-generation",
        cancellable=False,
        user_submittable=False,
    )
)


def run_stock_strategy_job(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.stock.strategy_service import (
        run_hk_connect_momentum_review_local_job,
        run_hk_pool_rotation_strategy_search_local_job,
        run_hk_pool_strategy_search_local_job,
    )

    job_type = context.job_type
    actions = {
        "stock.hk-pool-strategy-search": run_hk_pool_strategy_search_local_job,
        "stock.hk-pool-rotation-strategy-search": run_hk_pool_rotation_strategy_search_local_job,
        "stock.hk-connect-momentum-review-on-demand": run_hk_connect_momentum_review_local_job,
    }
    action = actions.get(job_type)
    if action is None:
        raise ValueError(f"未知股票策略作业：{job_type}")
    context.raise_if_cancelled()
    return action(context, payload)


for _stock_strategy_spec in (
    LocalJobSpec(
        job_type="stock.hk-pool-strategy-search",
        title="港股池策略搜索",
        handler=run_stock_strategy_job,
        resource_key="resource:stock-strategy",
        user_submittable=False,
    ),
    LocalJobSpec(
        job_type="stock.hk-pool-rotation-strategy-search",
        title="港股池轮动策略搜索",
        handler=run_stock_strategy_job,
        resource_key="resource:stock-strategy",
        user_submittable=False,
    ),
    LocalJobSpec(
        job_type="stock.hk-connect-momentum-review-on-demand",
        title="港股通动量即时复盘",
        handler=run_stock_strategy_job,
        resource_key="resource:stock-strategy",
        user_submittable=False,
    ),
):
    register_local_job(_stock_strategy_spec)


def _run_attendance_sheet_business_job(
    context: LocalJobContext,
    payload: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    import threading

    from backend.core.attendance.sheet_job_state import NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
    from backend.core.attendance.sheet_job_state import NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
    from backend.core.attendance.sheet_job_state import NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    from backend.core.attendance.sheet_job_state import get_clockin_link_detection_run_snapshot as _get_clockin_link_detection_run_snapshot
    from backend.core.attendance.sheet_job_state import get_registration_match_run_snapshot as _get_registration_match_run_snapshot
    from backend.core.attendance.sheet_job_state import request_cancel_clockin_link_detection_run as _request_cancel_clockin_link_detection_run
    from backend.core.attendance.sheet_job_state import request_cancel_registration_match_run as _request_cancel_registration_match_run
    from backend.core.attendance.clockin_detection import run_clockin_link_detection_job as _run_clockin_link_detection_background
    from backend.core.attendance.registration_matching import run_registration_composite_update_job as _run_registration_composite_update_background
    from backend.core.attendance.registration_matching import run_registration_order_match_job as _run_registration_order_match_background
    from backend.core.attendance.registration_matching import run_registration_user_match_job as _run_registration_user_match_background

    run_id = str(payload.get("run_id") or "").strip()
    if not run_id:
        raise ValueError("考勤表任务缺少 run_id。")
    if kind == "registration-match":
        action = str(payload.get("action") or "")
        targets = {
            NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH: _run_registration_user_match_background,
            NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH: _run_registration_order_match_background,
            NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE: _run_registration_composite_update_background,
        }
        target = targets.get(action)
        if target is None:
            raise ValueError(f"未知考勤表综合更新动作：{action}")
        snapshot_getter = _get_registration_match_run_snapshot
        cancel_business = _request_cancel_registration_match_run
        kwargs = {
            "run_id": run_id,
            "sheet_id": int(payload.get("sheet_id") or 0),
            "workbook_id": payload.get("workbook_id"),
            "current_user_snapshot": dict(payload.get("current_user_snapshot") or {}),
            "use_browser_fallback": bool(payload.get("use_browser_fallback")),
        }
    else:
        target = _run_clockin_link_detection_background
        snapshot_getter = _get_clockin_link_detection_run_snapshot
        cancel_business = _request_cancel_clockin_link_detection_run
        kwargs = {
            "run_id": run_id,
            "sheet_id": int(payload.get("sheet_id") or 0),
            "workbook_id": payload.get("workbook_id"),
            "current_user_snapshot": dict(payload.get("current_user_snapshot") or {}),
            "provider_id": str(payload.get("provider_id") or ""),
            "model": str(payload.get("model") or ""),
        }

    stop_watcher = threading.Event()

    def watch_cancel() -> None:
        while not stop_watcher.wait(0.5):
            try:
                context.raise_if_cancelled()
            except LocalJobCancelledError:
                cancel_business(run_id)
                return

    watcher = threading.Thread(target=watch_cancel, name=f"attendance-cancel-{run_id[:8]}", daemon=True)
    watcher.start()
    try:
        context.heartbeat(stage=kind, message="正在处理考勤表")
        target(**kwargs)
    finally:
        stop_watcher.set()
        watcher.join(timeout=1)
    state = snapshot_getter(run_id) or {}
    if state.get("status") == "cancelled":
        raise LocalJobCancelledError(str(state.get("message") or "考勤表任务已取消。"))
    if state.get("status") == "failed":
        raise RuntimeError(str(state.get("error_message") or state.get("message") or "考勤表任务失败。"))
    return {
        "run_id": run_id,
        "status": state.get("status"),
        "updated_count": int(state.get("updated_count") or 0),
        "error_count": int(state.get("error_count") or 0),
        "warning_count": int(state.get("warning_count") or 0),
    }


def run_attendance_registration_match(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    return _run_attendance_sheet_business_job(context, payload, kind="registration-match")


def run_attendance_clockin_link_detection(
    context: LocalJobContext,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return _run_attendance_sheet_business_job(context, payload, kind="clockin-link-detection")


for _attendance_spec in (
    LocalJobSpec(
        job_type="attendance.registration-match",
        title="考勤报名综合更新",
        handler=run_attendance_registration_match,
        resource_key=lambda payload: f"resource:note-sheet:{payload.get('sheet_id') or 'unknown'}",
        user_submittable=False,
    ),
    LocalJobSpec(
        job_type="attendance.clockin-link-detection",
        title="考勤打卡链接检测",
        handler=run_attendance_clockin_link_detection,
        resource_key=lambda payload: f"resource:note-sheet:{payload.get('sheet_id') or 'unknown'}",
        user_submittable=False,
    ),
):
    register_local_job(_attendance_spec)


def run_wechat_chat_book(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.library.wechat_chat_book_service import run_wechat_chat_book_local_job_payload

    context.raise_if_cancelled()
    context.heartbeat(stage="wechat-chat-book", message="正在准备整理群聊")
    return run_wechat_chat_book_local_job_payload(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="library.wechat-chat-book",
        title="微信群聊成书",
        handler=run_wechat_chat_book,
        resource_key=lambda payload: f"resource:wechat-chat-book:{payload.get('cache_key') or 'unknown'}",
        user_submittable=False,
    )
)


def run_skill_book_translation(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.library.skill_book_management import run_skill_book_translation_local_job_payload

    user_id = int(payload.get("user_id") or 0)
    if user_id <= 0:
        raise ValueError("Skill 手册翻译缺少 user_id。")

    def progress(current: int, total: int) -> None:
        context.heartbeat(
            stage="skill-book-translation",
            message=f"正在翻译 Skill 手册 {current}/{total}",
            progress_current=current,
            progress_total=total,
        )

    context.heartbeat(stage="skill-book-translation", message="正在扫描待翻译 Skill")
    return run_skill_book_translation_local_job_payload(
        user_id=user_id,
        progress_callback=progress,
    )


register_local_job(
    LocalJobSpec(
        job_type="library.skill-book-translation",
        title="Skill 手册翻译",
        handler=run_skill_book_translation,
        resource_key="resource:skill-book-translation",
        user_submittable=False,
    )
)


def run_wechat_archive_sync(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.messaging.wechat_archive_sync import (
        _run_wechat_archive_sync_job,
        _run_wechat_db_live_sync_job,
    )

    context.raise_if_cancelled()
    context.heartbeat(stage="wechat-archive", message="正在同步微信归档")
    if str(payload.get("mode") or "") == "db_storage_live":
        return _run_wechat_db_live_sync_job(payload)
    return _run_wechat_archive_sync_job(payload)


register_local_job(
    LocalJobSpec(
        job_type="archive.wechat-sync",
        title="微信数据同步",
        handler=run_wechat_archive_sync,
        resource_key="resource:wechat-archive",
        cancellable=False,
        user_submittable=False,
    )
)


from backend.core.messaging.wechat_official_jobs import run_official_articles

register_local_job(LocalJobSpec(
    job_type='wechat.official-articles', title='微信公众号最新文章读取', handler=run_official_articles,
    resource_key=lambda p: f"resource:wechat-official-articles:{p.get('account_id')}:{p.get('expected_username')}:{p.get('max_items', 3)}",
    cancellable=True, user_submittable=False,
))


def run_wechat_moments_archive(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.messaging.wechat_moments import run_wechat_moments_sync

    context.raise_if_cancelled()
    context.heartbeat(stage="wechat-moments", message="正在增量归档微信朋友圈")
    return run_wechat_moments_sync(payload)


register_local_job(
    LocalJobSpec(
        job_type="archive.wechat-moments",
        title="微信朋友圈增量归档",
        handler=run_wechat_moments_archive,
        resource_key="resource:wechat-archive",
        cancellable=False,
        user_submittable=False,
    )
)


def run_codex_diary_import(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from sqlmodel import Session

    from backend.core.notes.diary_management import run_diary_import
    from backend.db import engine
    from backend.models import CodexDiaryImportRun

    run_id = str(payload.get("run_id") or "").strip()
    user_id = int(payload.get("user_id") or 0)
    entry_specs = payload.get("entry_specs")
    root_identity = payload.get("root_identity")
    if not run_id or user_id <= 0 or not isinstance(entry_specs, list) or not isinstance(root_identity, dict):
        raise ValueError("codex_diary_import 参数不完整。")
    context.raise_if_cancelled()
    context.heartbeat(stage="codex-diary", message="正在导入 灵网任务日记")
    run_diary_import(
        engine,
        run_id=run_id,
        user_id=user_id,
        entry_specs=entry_specs,
        root_identity=root_identity,
    )
    with Session(engine) as session:
        business_run = session.get(CodexDiaryImportRun, run_id)
        if business_run is None:
            raise RuntimeError(f"Codex 日记业务 Run 不存在：{run_id}")
        if business_run.status == "failed":
            raise RuntimeError(business_run.error_message or "Codex 日记导入失败。")
        return {
            "run_id": run_id,
            "status": business_run.status,
            "created_note_count": int(business_run.created_note_count or 0),
        }


register_local_job(
    LocalJobSpec(
        job_type="notes.codex-diary-import",
        title="灵网任务日记导入",
        handler=run_codex_diary_import,
        resource_key="resource:codex-diary",
        user_submittable=False,
    )
)


def run_codex_diary_auto_import(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.notes.diary_management import run_codex_diary_auto_import_job
    from backend.db import engine

    context.raise_if_cancelled()
    context.heartbeat(stage="codex-diary-auto", message="正在导入昨日 灵网任务日记")
    result = run_codex_diary_auto_import_job(
        engine,
        str(payload.get("target_date") or "").strip() or None,
        trigger_reason=str(payload.get("trigger_reason") or "scheduled"),
    )
    # The business worker records errors instead of raising. Propagate them to
    # the scheduler so its failure retry policy can actually run.
    failures = [item for item in result.get("results", []) if item.get("status") == "failed"]
    if failures:
        details = "; ".join(
            f"{item.get('username') or item.get('user_id')}: {item.get('error_message') or '导入失败'}"
            for item in failures
        )
        raise RuntimeError(f"{result.get('date') or ''} Codex 日记自动导入失败：{details}")
    return result


register_local_job(
    LocalJobSpec(
        job_type="notes.codex-diary-auto-import",
        title="昨日 灵网任务日记导入",
        handler=run_codex_diary_auto_import,
        resource_key="resource:codex-diary",
        user_submittable=False,
    )
)


def run_git_reduction(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.git_reduction_service import run_git_reduction_local_job_payload

    run_id = str(payload.get("run_id") or "").strip()
    user_id = int(payload.get("user_id") or 0)
    if not run_id or user_id <= 0:
        raise ValueError("git_reduction 参数不完整。")
    context.raise_if_cancelled()
    context.heartbeat(stage="git-reduction", message="正在执行 Git 分层归纳")
    return run_git_reduction_local_job_payload(run_id=run_id, user_id=user_id)


register_local_job(
    LocalJobSpec(
        job_type="git.reduction",
        title="Git 分层归纳",
        handler=run_git_reduction,
        resource_key="resource:repo",
        user_submittable=False,
    )
)


def run_hk_pool_backtest(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.stock.strategy_service import run_hk_pool_backtest_local_job_payload

    def progress(result: Any) -> None:
        context.raise_if_cancelled()
        tested = int(getattr(result, "tested_count", 0) or 0)
        target = int(getattr(result, "target_count", 0) or 0)
        context.heartbeat(stage="stock-backtest", message=f"港股池回测 {tested}/{target}")

    context.raise_if_cancelled()
    context.heartbeat(stage="stock-backtest", message="正在执行港股池回测")
    return run_hk_pool_backtest_local_job_payload(payload, progress_callback=progress)


register_local_job(
    LocalJobSpec(
        job_type="stock.hk-pool-one-lot-backtest",
        title="港股池一手评分回测",
        handler=run_hk_pool_backtest,
        resource_key="resource:stock-backtest",
        user_submittable=False,
    )
)


def run_attendance_course_completion(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.attendance.course_completion import _run_attendance_course_completion_job_in_session

    context.raise_if_cancelled()
    context.heartbeat(stage="attendance-course-completion", message="正在执行考勤课程自动收尾")
    return _run_attendance_course_completion_job_in_session()


register_local_job(
    LocalJobSpec(
        job_type="attendance.course-completion",
        title="考勤课程自动收尾",
        handler=run_attendance_course_completion,
        resource_key="resource:repo",
        cancellable=False,
        user_submittable=False,
    )
)


def run_idle_maintenance(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.maintenance.idle_maintenance import run_idle_maintenance_once

    context.raise_if_cancelled()
    context.heartbeat(stage="idle-maintenance", message="正在执行闲时维护")
    result = run_idle_maintenance_once(queue_snapshot={"running": None, "pending": [], "recent": []})
    if result.get("status") == "failed":
        raise RuntimeError(str(result.get("error") or "闲时维护失败"))
    return result


register_local_job(
    LocalJobSpec(
        job_type="maintenance.idle",
        title="闲时维护",
        handler=run_idle_maintenance,
        resource_key="resource:repo",
        user_submittable=False,
    )
)


def run_storage_analysis(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.resources.storage_governance import scheduled_analysis_job

    context.raise_if_cancelled()
    context.heartbeat(stage="storage-analysis", message="正在执行资源备份存储治理")
    return scheduled_analysis_job()


register_local_job(
    LocalJobSpec(
        job_type="maintenance.storage-analysis",
        title="资源备份存储治理",
        handler=run_storage_analysis,
        resource_key="resource:storage-backup",
        cancellable=False,
        user_submittable=False,
    )
)


def run_music_process(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.music.service import run_music_local_job_payload

    context.raise_if_cancelled()
    context.heartbeat(stage="music", message="正在执行音乐处理")
    return run_music_local_job_payload(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="music.process",
        title="音乐分轨与转谱",
        handler=run_music_process,
        resource_key="resource:music-processing",
        user_submittable=False,
    )
)


def _run_parameterless_job(
    context: LocalJobContext,
    *,
    stage: str,
    message: str,
    action,
) -> dict[str, Any]:
    context.raise_if_cancelled()
    context.heartbeat(stage=stage, message=message)
    result = action()
    if is_dataclass(result) and not isinstance(result, type):
        return asdict(result)
    return result if isinstance(result, dict) else {"ok": True}


def run_attendance_summary_templates(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.attendance.workbook_registry import run_attendance_summary_template_job

    return _run_parameterless_job(
        context,
        stage="attendance-summary",
        message="正在生成考勤月度模板",
        action=run_attendance_summary_template_job,
    )


def run_market_quote_refresh(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_market_quote_refresh_job

    return _run_parameterless_job(
        context,
        stage="market-quotes",
        message="正在刷新市场行情",
        action=_run_market_quote_refresh_job,
    )


def run_market_intraday_persist(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_market_intraday_persist_job

    return _run_parameterless_job(
        context,
        stage="market-intraday",
        message="正在持久化盘中行情快照",
        action=_run_market_intraday_persist_job,
    )


def run_hk_connect_momentum_review(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_hk_connect_momentum_review_job

    return _run_parameterless_job(
        context,
        stage="hk-momentum-review",
        message="正在执行港股通动量复盘",
        action=_run_hk_connect_momentum_review_job,
    )


def run_git_maintenance_job(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.maintenance.git_maintenance_schedule import run_scheduled_git_maintenance

    return run_scheduled_git_maintenance(progress=lambda message: context.heartbeat(message=message))


def run_note_daily_maintenance(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.notes.maintenance import run_note_maintenance

    return _run_parameterless_job(
        context,
        stage="note-maintenance",
        message="正在整理星图笔记状态",
        action=run_note_maintenance,
    )


def run_sealed_docs_cleanup(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from sqlmodel import Session

    from backend.core.resources.sealed_docs import cleanup_inactive_resources
    from backend.db import engine

    context.raise_if_cancelled()
    context.heartbeat(stage="sealed-docs-cleanup", message="正在清理密件过期资源")
    with Session(engine) as session:
        result = cleanup_inactive_resources(session)
    return result


def run_note_sheet_page_snapshot_backfill(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_note_sheet_page_snapshot_backfill_job

    return _run_parameterless_job(
        context,
        stage="sheet-snapshot-backfill",
        message="正在补齐星云表格快照",
        action=_run_note_sheet_page_snapshot_backfill_job,
    )


def run_object_commit_retention(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_object_commit_retention_job

    return _run_parameterless_job(
        context,
        stage="commit-retention",
        message="正在清理协作提交日志",
        action=_run_object_commit_retention_job,
    )


def run_rime_context_refresh(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_rime_context_refresh_job

    return _run_parameterless_job(
        context,
        stage="rime-context-refresh",
        message="正在刷新 Rime 上下文树",
        action=_run_rime_context_refresh_job,
    )


def run_rime_context_lint(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.jobs.scheduler import _run_rime_context_lint_job

    return _run_parameterless_job(
        context,
        stage="rime-context-lint",
        message="正在检查 Rime 上下文",
        action=_run_rime_context_lint_job,
    )


def run_dp_tab_cleanup(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.devices.dp_browser_tab_cleanup import run_dp_browser_tab_cleanup

    return _run_parameterless_job(
        context,
        stage="browser-tab-cleanup",
        message="正在清理浏览器标签页",
        action=run_dp_browser_tab_cleanup,
    )


def run_ai_quota_refresh(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.quota_refresh import collect_ai_quota_snapshots

    return _run_parameterless_job(
        context,
        stage="ai-quota-refresh",
        message="正在采集本机 AI 额度",
        action=collect_ai_quota_snapshots,
    )


def run_hahamodel_errors(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.providers.hahamodel_errors import collect_hahamodel_daily_errors
    return _run_parameterless_job(context, stage='hahamodel-errors',
                                 message='正在统计 hahamodel 每日错误', action=collect_hahamodel_daily_errors)


def run_hahamodel_balance(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.quota_refresh import collect_hahamodel_daily_balance
    return _run_parameterless_job(context, stage='hahamodel-balance',
                                 message='正在检查 hahamodel 账户余额', action=collect_hahamodel_daily_balance)


def run_origincoder_balance(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.providers.origincoder_balance import collect_origincoder_balance

    def collect():
        snapshot = collect_origincoder_balance()
        if snapshot.get('error'):
            raise RuntimeError(snapshot['error'])
        return snapshot

    return _run_parameterless_job(context, stage='origincoder-balance',
                                  message='正在检查 OriginCoder 账户余额', action=collect)


def run_exchange_rates_refresh(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.reference_data.exchange_rates import refresh_exchange_rates
    return _run_parameterless_job(context, stage='exchange-rates', message='正在更新参考汇率',
                                  action=lambda: refresh_exchange_rates(force=True))


def run_public_frontend_deploy(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.runtime.public_frontend_deploy import run_public_frontend_deploy_check

    return _run_parameterless_job(
        context,
        stage="frontend-deploy",
        message="正在检查公共前端发布",
        action=run_public_frontend_deploy_check,
    )


def run_desktop_layout_alignment(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.runtime.desktop_layout import run_desktop_layout

    context.raise_if_cancelled()
    context.heartbeat(stage="desktop-layout", message="正在检查桌面布局对齐")
    result = run_desktop_layout(apply=bool(payload.get('apply', True)), cancel_check=context.raise_if_cancelled)
    print(f"Desktop layout: {result['status']}; applied={result.get('applied', False)}")
    return result


def run_wechat_unread_cleanup(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.messaging.wechat_unread_cleanup import run_unread_cleanup
    return run_unread_cleanup(cancel_check=context.raise_if_cancelled,
        report=lambda message: context.heartbeat(stage='wechat-unread', message=message))


def run_ruanyf_weekly_note(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.notes.weekly_scheduler import run_ruanyf_weekly_note_job

    return _run_parameterless_job(
        context,
        stage="ruanyf-weekly-note",
        message="正在更新阮一峰周刊笔记",
        action=run_ruanyf_weekly_note_job,
    )


def run_ruanyf_weekly_book(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.notes.weekly_scheduler import run_ruanyf_weekly_book_job

    return _run_parameterless_job(
        context,
        stage="ruanyf-weekly-book",
        message="正在更新阮一峰周刊图书",
        action=run_ruanyf_weekly_book_job,
    )


def run_ruanyf_weekly_excerpt_book(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.library.ruanyf_weekly_excerpt_book import run_ruanyf_weekly_excerpt_book_job

    return _run_parameterless_job(
        context,
        stage="ruanyf-weekly-excerpt-book",
        message="正在整理科技周刊摘抄图书",
        action=run_ruanyf_weekly_excerpt_book_job,
    )


def run_tibo_x_archive(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    del payload
    from backend.core.library.x_archive import run_tibo_x_archive_job

    return _run_parameterless_job(
        context,
        stage="tibo-x-archive",
        message="正在同步 Tibo X 摘录",
        action=run_tibo_x_archive_job,
    )


def run_xiaoe_incremental_update(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.xiaoe.incremental_job import run_xiaoe_incremental_update

    return _run_parameterless_job(
        context,
        stage="xiaoe-incremental-update",
        message="正在执行小鹅通课程增量归档",
        action=lambda: run_xiaoe_incremental_update(
            video_only=payload.get("video_only") is True,
            retry_special=payload.get("retry_special") is True,
        ),
    )


def run_skilldep_auto_finalize(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.skilldep_materials.auto_finalize_queue import run_one

    return _run_parameterless_job(
        context,
        stage="skilldep-auto-finalize",
        message="正在扫描并整理 SkillDep 待整理素材",
        action=lambda: run_one(dry_run=payload.get("dry_run") is True),
    )


def run_skilldep_maintenance(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.skilldep_materials.maintenance import run_check
    return _run_parameterless_job(context, stage="skilldep-maintenance",
                                 message="正在检查 SkillDep 实际增量并推进下载和整理", action=run_check)


def run_skilldep_resume(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.skilldep_materials.resume_queue import tick

    return _run_parameterless_job(
        context,
        stage="skilldep-resume",
        message="正在调度 SkillDep 续采队列",
        action=lambda: tick(dry_run=payload.get("dry_run") is True),
    )


def run_skilldep_delivery(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.skilldep_materials.delivery_export import run_delivery
    return run_delivery(context, payload)


def run_skilldep_delivery_watch(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    import time
    from backend.core.skilldep_materials.delivery_watch import run_check, TASK_KEY
    from backend.core.jobs.scheduler import set_background_task_enabled, is_background_task_enabled
    # The independent worker keeps the 30-minute cadence even while a busy
    # API supervisor defers its own reload. Scheduler deduplicates this owner
    # and takes over Codex escalation if this worker reports a real fault.
    while True:
        started = time.monotonic()
        context.heartbeat(stage='delivery-watch', message='正在检查 SkillDep 打包、上传和 Worker 状态')
        result = run_check()
        if result.get('complete'):
            set_background_task_enabled(TASK_KEY, False)
            return result
        if not payload.get('continuous'):
            return result
        due = started + 1800
        context.heartbeat(stage='delivery-watch-wait', message='本轮交付巡检通过，30分钟内再次检查',
                          metadata={'next_check_at': time.time()+max(0, due-time.monotonic())})
        while time.monotonic() < due:
            context.raise_if_cancelled()
            if not is_background_task_enabled(TASK_KEY):
                return {'disabled': True, 'last_check': result}
            time.sleep(min(10, due-time.monotonic()))


for _spec in (
    LocalJobSpec("skilldep.delivery-watch", run_skilldep_delivery_watch, "resource:skilldep-delivery-watch", "SkillDep 交付半小时巡检"),
    # Independent frozen batches can build/verify concurrently; the netdisk
    # provider separately serializes account and native desktop submissions.
    LocalJobSpec("skilldep.delivery-export", run_skilldep_delivery,
                 lambda payload: 'resource:skilldep-delivery:' + str(Path(payload['state']).resolve()).casefold(),
                 "SkillDep 已验收素材交付上传"),
    LocalJobSpec("skilldep.maintenance", run_skilldep_maintenance, "resource:skilldep-maintenance", "SkillDep 半小时巡检"),
    LocalJobSpec("skilldep.resume", run_skilldep_resume, "resource:skilldep-resume", "SkillDep 续采队列"),
    LocalJobSpec("skilldep.auto-finalize", run_skilldep_auto_finalize, "resource:skilldep-finalize", "SkillDep 自动整理队列"),
    LocalJobSpec("notes.daily-maintenance", run_note_daily_maintenance, "resource:note-maintenance", "星图笔记每日整理"),
    LocalJobSpec("git.maintenance", run_git_maintenance_job, "resource:git-maintenance", "Git 维护", cancellable=False),
    LocalJobSpec("attendance.summary-templates", run_attendance_summary_templates, "resource:attendance-sheets", "考勤月度模板"),
    LocalJobSpec("stock.market-quote-refresh", run_market_quote_refresh, "resource:stock", "市场行情刷新"),
    LocalJobSpec("stock.market-intraday-persist", run_market_intraday_persist, "resource:stock", "盘中行情快照"),
    LocalJobSpec("stock.hk-connect-momentum-review", run_hk_connect_momentum_review, "resource:stock", "港股通动量复盘"),
    LocalJobSpec("notes.sheet-page-snapshot-backfill", run_note_sheet_page_snapshot_backfill, "resource:note-sheets", "星云表格快照补齐"),
    LocalJobSpec("collaboration.commit-retention", run_object_commit_retention, "resource:collaboration", "协作提交日志清理"),
    LocalJobSpec(SEALED_DOCS_CLEANUP_JOB_TYPE, run_sealed_docs_cleanup, "resource:sealed-docs-cleanup", "密件过期资源清理"),
    LocalJobSpec("rime.context-refresh", run_rime_context_refresh, "resource:rime", "Rime 上下文刷新"),
    LocalJobSpec("rime.context-lint", run_rime_context_lint, "resource:rime", "Rime 上下文检查"),
    LocalJobSpec("browser.dp-tab-cleanup", run_dp_tab_cleanup, "resource:browser", "浏览器标签页清理"),
    LocalJobSpec("ai.quota-refresh", run_ai_quota_refresh, "resource:codex-cli", "本机 AI 额度自动更新"),
    LocalJobSpec('ai.hahamodel-errors', run_hahamodel_errors, 'resource:hahamodel-browser', 'hahamodel 每日错误统计'),
    LocalJobSpec('ai.hahamodel-balance', run_hahamodel_balance, 'resource:hahamodel-browser', 'hahamodel 每日余额检查'),
    LocalJobSpec(ORIGINCODER_BALANCE_JOB_TYPE, run_origincoder_balance, 'resource:origincoder-balance', 'OriginCoder 每日余额检查'),
    LocalJobSpec("reference.exchange-rates-refresh", run_exchange_rates_refresh, "resource:exchange-rates", "参考汇率周更"),
    LocalJobSpec("frontend.public-deploy-check", run_public_frontend_deploy, "resource:repo", "公共前端发布检查"),
    LocalJobSpec("desktop.layout-alignment", run_desktop_layout_alignment, "resource:desktop-layout", "桌面布局对齐"),
    LocalJobSpec('wechat.clear-unread', run_wechat_unread_cleanup, 'resource:wechat-unread', '微信未读红点清理'),
    LocalJobSpec("notes.ruanyf-weekly-note", run_ruanyf_weekly_note, "resource:ruanyf-weekly", "阮一峰周刊笔记"),
    LocalJobSpec("library.ruanyf-weekly-book", run_ruanyf_weekly_book, "resource:ruanyf-weekly", "阮一峰周刊图书"),
    LocalJobSpec("library.ruanyf-weekly-excerpt-book", run_ruanyf_weekly_excerpt_book, "resource:ruanyf-weekly", "科技周刊摘抄入书"),
    LocalJobSpec("library.tibo-x-archive", run_tibo_x_archive, "resource:tibo-x-archive", "Tibo X 摘录归档"),
    LocalJobSpec("archive.xiaoe-incremental-update", run_xiaoe_incremental_update, "resource:xiaoe-archive", "小鹅通课程增量归档"),
    LocalJobSpec("archive.xiaoe-video-recheck", run_xiaoe_incremental_update, "resource:xiaoe-archive", "小鹅通视频异常复核"),
):
    register_local_job(_spec)


def run_auto_git_commit(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.ai.auto_git_commit import run_auto_git_commit_worker
    from backend.db import engine

    run_id = str(payload.get("run_id") or "").strip()
    if not run_id:
        raise ValueError("auto_git_commit 缺少 run_id。")
    context.heartbeat(stage="auto-git-commit", message="正在执行自动 Git 提交")
    run_auto_git_commit_worker(engine, run_id, raise_on_failure=True)
    return {"run_id": run_id}


register_local_job(
    LocalJobSpec(
        job_type="maintenance.auto-git-commit",
        title="自动 Git 提交",
        handler=run_auto_git_commit,
        resource_key="resource:repo",
        cancellable=False,
        user_submittable=False,
    )
)


def run_note_metadata_feedback_optimization(
    context: LocalJobContext,
    payload: dict[str, Any],
) -> dict[str, Any]:
    from sqlmodel import Session

    from backend.core.notes.metadata_feedback import run_note_metadata_feedback_optimization_worker
    from backend.db import engine
    from backend.models import NoteMetadataFeedbackOptimizationRun

    run_id = str(payload.get("run_id") or "").strip()
    if not run_id:
        raise ValueError("元标签反馈优化缺少 run_id。")
    context.raise_if_cancelled()
    context.heartbeat(stage="metadata-feedback", message="正在分析元标签反馈")
    run_note_metadata_feedback_optimization_worker(engine, run_id)
    with Session(engine) as session:
        business_run = session.get(NoteMetadataFeedbackOptimizationRun, run_id)
        if business_run is None:
            raise RuntimeError(f"元标签反馈业务 Run 不存在：{run_id}")
        if business_run.status == "failed":
            raise RuntimeError(business_run.error_message or "元标签反馈优化失败。")
        return {
            "run_id": run_id,
            "status": business_run.status,
            "sample_count": int(business_run.sample_count or 0),
            "changed_files": list(business_run.changed_files or []),
        }


register_local_job(
    LocalJobSpec(
        job_type="notes.metadata-feedback-optimization",
        title="元标签反馈优化",
        handler=run_note_metadata_feedback_optimization,
        resource_key="resource:repo",
        cancellable=False,
        user_submittable=False,
    )
)


def run_task_pool_attempt(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.task_pool.execution import run_attempt_job

    return run_attempt_job(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="task-pool.attempt",
        title="任务池执行尝试",
        handler=run_task_pool_attempt,
        resource_key=lambda payload: f"resource:task-pool:{payload.get('taskId') or 'unknown'}:{payload.get('attempt') or 0}",
        user_submittable=False,
    )
)


def run_task_pool_plan(context: LocalJobContext, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.core.task_pool.planning_job import run_plan_job

    return run_plan_job(context, payload)


register_local_job(
    LocalJobSpec(
        job_type="task-pool.plan",
        title="任务池规划",
        handler=run_task_pool_plan,
        resource_key=lambda payload: f"resource:task-pool-plan:{payload.get('ownerId') or 0}:{payload.get('planRunId') or 'unknown'}",
        user_submittable=False,
    )
)

register_local_job(LocalJobSpec(job_type='video_study_import', title='导入 B 站视频',
                                handler=run_video_study_import, resource_key=lambda p: 'video-study-import:' + p['video_id'],
                                cancellable=False))

register_local_job(LocalJobSpec(job_type=VIDEO_STUDY_BATCH_JOB, title='批量导入 B 站视频',
                                handler=run_video_study_batch_import, cancellable=False))

register_local_job(LocalJobSpec(job_type='video_study_punctuation', title='整理字幕标点',
    handler=run_video_study_punctuation, resource_key=lambda p: 'video-punctuation:' + p['video_id'],
    cancellable=False))

register_local_job(LocalJobSpec(job_type='video_study_punctuation_library', title='全库字幕标点检查补齐',
    handler=run_video_study_punctuation_library, resource_key='video-punctuation-library', cancellable=False))

register_local_job(LocalJobSpec(job_type='video_study_subscriptions', title='视频工坊 UP 主更新',
                                handler=run_video_study_subscriptions,
                                resource_key='video-study-subscriptions', cancellable=False))

def run_chan_transcription(context, payload):
    from backend.core.video.chan_transcription import run_chan_transcription_slice
    return run_chan_transcription_slice()

register_local_job(LocalJobSpec(job_type='chan_transcription', title='禅课闲时字幕补齐',
                                handler=run_chan_transcription, resource_key='video-study-import',
                                cancellable=False))


def run_video_study_ocr(context, payload):
    from backend.core.video.ocr_jobs import run_video_study_ocr_slice
    result = run_video_study_ocr_slice(video_id=payload.get('video_id'))
    if result.get('status') == 'corrected' and result.get('video_id'):
        from backend.core.video.bilibili_import import queue_readable_subtitles
        queue_readable_subtitles(result['video_id'])
    return result


register_local_job(LocalJobSpec(job_type='video_study_ocr', title='闲时画面字幕校正',
                                handler=run_video_study_ocr, resource_key='video-study-ocr',
                                cancellable=False))


def run_video_study_subtitles(context, payload):
    from backend.core.video.bilibili_import import prepare_bilibili_subtitles
    return prepare_bilibili_subtitles(payload['video_id'], progress=lambda message: context.heartbeat(message=message))

register_local_job(LocalJobSpec(job_type='video_study_subtitles', title='后台补齐视频字幕',
                                handler=run_video_study_subtitles,
                                resource_key=lambda p: 'video-study-subtitles:' + p['video_id'],
                                cancellable=False))


def run_video_study_timing(context, payload):
    from backend.core.video.timing import refine_study_timing
    return refine_study_timing(payload['video_id'], progress=lambda message: context.heartbeat(message=message))

register_local_job(LocalJobSpec(job_type='video_study_timing', title='细化字幕定位时间轴',
    handler=run_video_study_timing, resource_key='video-study-import', cancellable=False))


def run_video_study_archive(context, payload):
    from backend.core.video.archive import archive_video_collection
    result = archive_video_collection(payload['folder_id'], payload['root_dir'],
        progress=lambda message: context.heartbeat(message=message))
    if payload.get('close_session_tab'):
        import json
        from pathlib import Path
        from backend.core.devices.dp_browser import connect_codeyun_dp_browser
        marker = Path(payload['root_dir']) / 'browser-tab.json'
        if marker.exists():
            try:
                tab = connect_codeyun_dp_browser().get_tab(json.loads(marker.read_text())['tab_id'])
                if tab and tab.url.startswith('https://www.bilibili.com/'):
                    tab.close()
            except Exception:
                pass
            marker.unlink(missing_ok=True)
    if result['failed']:
        raise RuntimeError(f"完整下载 {len(result['done'])}/{result['total']}，{len(result['failed'])} 项未完成，详见归档状态文件")
    return {'total': result['total'], 'done': len(result['done']), 'failed': len(result['failed']), 'root': result['root']}

register_local_job(LocalJobSpec(job_type='video_study_archive', title='下载视频系列到数据盘',
    handler=run_video_study_archive, resource_key='video-study-archive', cancellable=False))


def run_video_study_cache(context, payload):
    from backend.core.video.cache import cache_bilibili_video
    return cache_bilibili_video(payload['video_id'], progress=lambda message: context.heartbeat(message=message))


register_local_job(LocalJobSpec(job_type='video_study_cache', title='下载 B 站视频到本机',
    handler=run_video_study_cache, resource_key=lambda payload: 'video-study-cache:' + str(payload['owner_id']) + ':' + payload['video_id'],
    cancellable=False))


def run_video_study_prepare_local(context, payload):
    from backend.core.video.local_series import prepare_titan_video
    return prepare_titan_video(payload['video_id'], progress=lambda message: context.heartbeat(message=message))


from backend.core.video.local_series import PREPARE_JOB

register_local_job(LocalJobSpec(job_type=PREPARE_JOB, title='准备本地剧集网页播放',
    handler=run_video_study_prepare_local,
    resource_key=lambda payload: f"{PREPARE_JOB}:{payload['owner_id']}:{payload['video_id']}",
    cancellable=False))


def run_diary_calendar_title(context, payload):
    from backend.core.notes.month_titles import run_calendar_title_job
    return run_calendar_title_job(context, payload)

register_local_job(LocalJobSpec(job_type="notes.calendar-title", title="生成日记月份或年份标题",
    handler=run_diary_calendar_title, resource_key=lambda payload: f"diary-title:{payload['user_id']}:{payload['period']}", cancellable=True))
