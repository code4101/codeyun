"""``/api/job-intel``：本机所有者私有的公开岗位情报 API（全部路由要求 superuser）。

约定：列表返回 ``{"items", "total", ...}``；未知 id → 404；参数/配置校验失败 → 422，
``detail`` 为可直接展示的中文原因。采集通过 Local Job 异步执行，``POST /collect`` 立即返回。
响应只含岗位/画像/调度业务数据，不含凭据、令牌或本机日志路径。
"""
from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from backend.core.access.auth import get_current_active_superuser
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot

from . import profile as profile_store
from . import scheduled, storage
from .export import EXPORT_MAX_ROWS, prepare_jobs_export
from .profile import JobProfile, SourcesConfig

router = APIRouter(dependencies=[Depends(get_current_active_superuser)])
JOB_EXPORT_MEDIA_TYPE = "application/vnd.codeyun.job-export-snapshot+json"
JOB_EXPORT_MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024

IgnoredFilter = Literal["exclude", "only", "all"]
JOB_RUN_FIELDS = ("id", "job_type", "status", "running", "stage", "message", "result", "error",
                  "queued_at", "started_at", "finished_at", "heartbeat_at")


class JobFlagsUpdate(BaseModel):
    starred: bool | None = None
    ignored: bool | None = None
    note: str | None = Field(None, max_length=500)


class KeywordsUpdate(BaseModel):
    items: list[str] = Field(..., min_length=1, max_length=30)


class KeywordGenerateRequest(BaseModel):
    use_ai: bool = False


class ScheduleUpdate(BaseModel):
    enabled: bool


def _job_filters(q: str, company_id: int | None, starred: bool | None, ignored: IgnoredFilter,
                 location: str, work_type: str, sort: str) -> dict[str, Any]:
    return {"q": q, "company_id": company_id, "starred": starred,
            "ignored": {"exclude": False, "only": True, "all": None}[ignored],
            "location": location, "work_type": work_type, "sort": sort}


def _public_job_run(run: Any) -> dict[str, Any]:
    from backend.core.jobs.local_runtime import serialize_local_job_run

    data = serialize_local_job_run(run)
    return {key: data.get(key) for key in JOB_RUN_FIELDS}


def _ai_chat(system: str, user: str) -> tuple[str, str]:
    """Project AI contract with the ``ds`` provider; model/URL/credentials come from its config."""
    from backend.core.ai.chat import chat_with_provider

    result = chat_with_provider(
        provider_id="ds", system_prompt=system, messages=[{"role": "user", "content": user}],
        temperature=0.2, timeout_seconds=60,
    )
    content = str(result.get("content") or "").strip()
    if not content:
        raise RuntimeError("AI 未返回内容")
    return content, str(result.get("model") or "")


@router.get("/summary")
def get_summary() -> dict[str, Any]:
    """Counts (jobs, companies, starred, ignored, new_24h, changed_24h), ``last_run`` and ``sources`` health."""
    return storage.summary()


@router.get("/jobs")
def list_jobs(
    q: str = "", company_id: int | None = None, starred: bool | None = None,
    ignored: IgnoredFilter = "exclude", location: str = "", work_type: str = "",
    sort: Literal["score", "last_seen", "first_seen", "last_changed", "published_at"] = "score",
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Paginated jobs ``{items, total, limit, offset}``; ``ignored`` = exclude (default) / only / all."""
    return storage.list_jobs(**_job_filters(q, company_id, starred, ignored, location, work_type, sort),
                             limit=limit, offset=offset)


@router.get("/jobs/export.csv")
def export_jobs(
    q: str = "", company_id: int | None = None, starred: bool | None = None,
    ignored: IgnoredFilter = "exclude", location: str = "", work_type: str = "",
    sort: Literal["score", "last_seen", "first_seen", "last_changed", "published_at"] = "score",
    *, request: Request = None,
) -> Response:
    """CSV (UTF-8 BOM) of *all* matching jobs up to ``EXPORT_MAX_ROWS``.

    Headers ``X-Export-Total`` / ``X-Export-Count`` / ``X-Export-Truncated`` / ``X-Export-Limit``;
    a truncated file also ends with a ``#`` note row.
    """
    internal = request is not None and accepts_local_gateway_snapshot(request, JOB_EXPORT_MEDIA_TYPE)
    body, meta, snapshot = prepare_jobs_export(
        max_rows=EXPORT_MAX_ROWS,
        max_snapshot_bytes=JOB_EXPORT_MAX_SNAPSHOT_BYTES if internal else 0,
        **_job_filters(q, company_id, starred, ignored, location, work_type, sort),
    )
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return Response(content=body, media_type=JOB_EXPORT_MEDIA_TYPE if snapshot else "text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="job-intel-{stamp}.csv"',
        "X-Export-Total": str(meta["total"]), "X-Export-Count": str(meta["exported"]),
        "X-Export-Truncated": "1" if meta["truncated"] else "0", "X-Export-Limit": str(EXPORT_MAX_ROWS),
        "Access-Control-Expose-Headers": "X-Export-Total, X-Export-Count, X-Export-Truncated, X-Export-Limit",
    })


@router.get("/jobs/{job_id}")
def get_job(job_id: int) -> dict[str, Any]:
    """Full job incl. snapshots, evidence, ``score_detail`` and ``changes``."""
    job = storage.get_job(job_id)
    if job is None:
        raise HTTPException(404, "岗位不存在")
    return job


@router.patch("/jobs/{job_id}")
def update_job(job_id: int, payload: JobFlagsUpdate) -> dict[str, Any]:
    """Update user flags; returns ``{job_id, starred, ignored, note}``."""
    try:
        return storage.update_job_flags(job_id, **payload.model_dump())
    except KeyError:
        raise HTTPException(404, "岗位不存在") from None


@router.get("/companies")
def list_companies(q: str = "", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    """Companies ``{items: [{id, name, url, first_seen, last_seen, job_count, max_score}], total}``."""
    return storage.list_companies(q=q, limit=limit, offset=offset)


@router.get("/runs")
def list_runs(limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    """Collection runs newest first ``{items, total}``."""
    return storage.list_runs(limit=limit, offset=offset)


@router.get("/runs/{run_id}")
def get_run(run_id: int) -> dict[str, Any]:
    run = storage.get_run(run_id)
    if run is None:
        raise HTTPException(404, "运行记录不存在")
    return run


@router.get("/profile")
def get_profile() -> JobProfile:
    return profile_store.load_profile()


@router.put("/profile")
def put_profile(payload: JobProfile) -> dict[str, Any]:
    """Save profile (keywords regenerate by rule when the profile changed), rescore all jobs,
    and sync the daily schedule time when ``daily_time`` changed.

    Returns ``{profile, rescored, schedule_synced}``.
    """
    previous_time = profile_store.load_profile().daily_time
    saved = profile_store.save_profile(payload)
    rescored = storage.rescore_jobs(saved)
    synced = saved.daily_time != previous_time
    if synced:
        scheduled.sync_schedule_policy(saved.daily_time)
    return {"profile": saved, "rescored": rescored, "schedule_synced": synced}


@router.put("/keywords")
def put_keywords(payload: KeywordsUpdate) -> JobProfile:
    """Replace search keywords manually (``keywords.source="manual"``)."""
    try:
        return profile_store.set_manual_keywords(payload.items)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/keywords/generate")
def generate_keywords(payload: KeywordGenerateRequest) -> dict[str, Any]:
    """Regenerate keywords. ``use_ai=true`` calls the ``ds`` AI provider once; on failure the rule
    keywords are saved and ``{ok: false, error}`` is returned (HTTP 200, visible to the user).

    Returns ``{ok, used_ai, error, profile}``.
    """
    return profile_store.generate_keywords(use_ai=payload.use_ai, chat=_ai_chat if payload.use_ai else None)


@router.get("/sources")
def get_sources() -> SourcesConfig:
    return profile_store.load_sources()


@router.put("/sources")
def put_sources(payload: SourcesConfig) -> SourcesConfig:
    """Validate (public http(s) URLs only) and save sources; 422 with the reason otherwise."""
    try:
        return profile_store.save_sources(payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/collect", status_code=202)
def collect(user: Any = Depends(get_current_active_superuser)) -> dict[str, Any]:
    """Queue a manual collection Local Job and return at once: ``{job_id, created, status}``."""
    return scheduled.enqueue_collection("manual", user_id=getattr(user, "id", None))


@router.get("/collect/{job_id}")
def get_collect_job(job_id: str) -> dict[str, Any]:
    """Local Job state ``{id, status, running, stage, message, result, error, ...timestamps}``;
    ``result`` is the ``run_collection`` result once finished."""
    from backend.core.jobs.local_runtime import get_local_job_run

    run = get_local_job_run(job_id)
    if run is None or run.job_type != scheduled.JOB_TYPE:
        raise HTTPException(404, "采集任务不存在")
    return _public_job_run(run)


@router.get("/schedule")
def get_schedule() -> dict[str, Any]:
    """Daily schedule and active job (see ``scheduled.schedule_status``)."""
    status = scheduled.schedule_status()
    if status["active_job"]:
        status["active_job"] = {key: status["active_job"].get(key) for key in JOB_RUN_FIELDS}
    return status


@router.put("/schedule")
def put_schedule(payload: ScheduleUpdate) -> dict[str, Any]:
    """Enable/disable the daily collection (time from ``profile.daily_time``)."""
    scheduled.set_schedule_enabled(payload.enabled)
    return get_schedule()
