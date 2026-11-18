"""Git reduction application: submission, progress projection and worker execution.

HTTP validates the active user/device entry before calling start/get. Durable runs
belong to GitReductionRun; this module alone owns the legacy process-local progress
cache and lock. Local Job owns dispatch/resource exclusion; explicit transient
credentials retain the existing process-local worker path and never enter its queue.
Git collection/commit and AI reduction remain in their existing providers. This is
staged application code, not an independently hot-reloaded worker or new lifecycle.
"""
import threading
import time
from typing import Any, Dict, Optional
from fastapi import HTTPException
from sqlmodel import Session
from backend.db import engine
from backend.models import GitReductionRun, User, UserDevice
from backend.core.ai.git_commit import AiGitCommitError, resolve_ai_git_commit_runtime_config
from backend.core.ai.git_reduction import generate_ai_git_commit_draft_hierarchical
from backend.core.ai.git_tools import collect_git_reduction_source_units, create_git_commit
from backend.core.jobs.local_runtime import submit_local_job
from backend.core.devices.http_proxy import (
    fetch_remote_json as _fetch_remote_json,
    raise_remote_json_error as _raise_remote_json_error,
)
from backend.core.ai.git_contracts import (
    GitToolStartReductionRunRequest, GitReductionRunRead, GitToolReduceResponse,
    GitToolCommitRequest, GitToolCommitResponse,
    GitToolReductionInputRequest, GitToolReductionInputResponse,
)

_GIT_REDUCTION_RUN_STATE: Dict[str, Dict[str, Any]] = {}
_GIT_REDUCTION_RUN_STATE_LOCK = threading.Lock()


def _serialize_git_reduction_run(run: GitReductionRun) -> GitReductionRunRead:
    result_payload = dict(run.result_json or {})
    commit_payload = dict(run.commit_json or {})
    return GitReductionRunRead(
        id=run.id,
        entry_id=run.entry_id,
        cwd=run.cwd,
        provider=run.provider,
        model=run.model,
        style=run.style,
        include_body=bool(run.include_body),
        branch_factor=int(run.branch_factor or 10),
        auto_commit=bool(run.auto_commit),
        add_all=bool(run.add_all),
        status=run.status,
        repo_root=run.repo_root or "",
        branch=run.branch or "",
        source_unit_count=int(run.source_unit_count or 0),
        source_unit_truncated_count=int(run.source_unit_truncated_count or 0),
        estimated_level_count=int(run.estimated_level_count or 0),
        current_level_index=int(run.current_level_index or 0),
        current_level_chunk_count=int(run.current_level_chunk_count or 0),
        current_level_completed_chunk_count=int(run.current_level_completed_chunk_count or 0),
        completed_chunk_count=int(run.completed_chunk_count or 0),
        level_count=int(run.level_count or 0),
        node_count=int(run.node_count or 0),
        error_message=run.error_message,
        result=GitToolReduceResponse.model_validate(result_payload) if result_payload else None,
        commit=GitToolCommitResponse.model_validate(commit_payload) if commit_payload else None,
        created_at=run.created_at,
        finished_at=run.finished_at,
        updated_at=run.updated_at,
    )


def _store_git_reduction_run_state(user_id: int, run_payload: Dict[str, Any]) -> None:
    payload = dict(run_payload)
    payload["_user_id"] = user_id
    with _GIT_REDUCTION_RUN_STATE_LOCK:
        _GIT_REDUCTION_RUN_STATE[str(payload["id"])] = payload


def _load_git_reduction_run_state(user_id: int, entry_id: str, run_id: str) -> Optional[GitReductionRunRead]:
    with _GIT_REDUCTION_RUN_STATE_LOCK:
        payload = dict(_GIT_REDUCTION_RUN_STATE.get(run_id) or {})
    if not payload:
        return None
    if int(payload.pop("_user_id", 0) or 0) != int(user_id):
        return None
    if str(payload.get("entry_id") or "") != str(entry_id):
        return None
    return GitReductionRunRead.model_validate(payload)


def _get_git_reduction_run_or_404(
    session: Session,
    current_user: User,
    entry_id: str,
    run_id: str,
) -> GitReductionRun:
    run = session.get(GitReductionRun, run_id)
    if not run or run.user_id != current_user.id or run.entry_id != entry_id:
        raise HTTPException(status_code=404, detail="Git reduction run not found")
    return run


def _load_git_reduction_input(entry: UserDevice, cwd: str) -> dict[str, Any]:
    if entry.mode == "local":
        return collect_git_reduction_source_units(cwd)
    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/git-tools/reduction-input",
        json_body=GitToolReductionInputRequest(cwd=cwd).model_dump(),
        timeout=60,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    return GitToolReductionInputResponse.model_validate(payload).model_dump()


def _run_git_reduction_worker(
    *,
    user_id: int,
    run_id: str,
    entry_snapshot: dict[str, Any],
    initial_run_payload: dict[str, Any],
    provider_id: str,
    base_url: Optional[str],
    api_key: Optional[str],
    model: Optional[str],
    extra_providers: tuple[Any, ...],
) -> None:
    with Session(engine) as session:
        run = session.get(GitReductionRun, run_id)
        entry = UserDevice.model_validate(entry_snapshot)
        state = dict(initial_run_payload)

        def publish_state() -> None:
            _store_git_reduction_run_state(user_id, state)

        def sync_row() -> None:
            if not run:
                return
            run.provider = str(state.get("provider") or run.provider or "")
            run.model = str(state.get("model") or run.model or "")
            run.style = str(state.get("style") or run.style or "summary")
            run.include_body = bool(state.get("include_body", run.include_body))
            run.branch_factor = int(state.get("branch_factor") or run.branch_factor or 10)
            run.auto_commit = bool(state.get("auto_commit", run.auto_commit))
            run.add_all = bool(state.get("add_all", run.add_all))
            run.status = str(state.get("status") or run.status or "running")
            run.repo_root = str(state.get("repo_root") or "")
            run.branch = str(state.get("branch") or "")
            run.source_unit_count = int(state.get("source_unit_count") or 0)
            run.source_unit_truncated_count = int(state.get("source_unit_truncated_count") or 0)
            run.estimated_level_count = int(state.get("estimated_level_count") or 0)
            run.current_level_index = int(state.get("current_level_index") or 0)
            run.current_level_chunk_count = int(state.get("current_level_chunk_count") or 0)
            run.current_level_completed_chunk_count = int(state.get("current_level_completed_chunk_count") or 0)
            run.completed_chunk_count = int(state.get("completed_chunk_count") or 0)
            run.level_count = int(state.get("level_count") or 0)
            run.node_count = int(state.get("node_count") or 0)
            run.error_message = state.get("error_message")
            run.result_json = dict(state.get("result") or {})
            run.commit_json = dict(state.get("commit") or {})
            run.updated_at = float(state.get("updated_at") or time.time())
            run.finished_at = state.get("finished_at")
            session.add(run)
            session.commit()

        def update_progress(event: dict[str, Any]) -> None:
            event_type = str(event.get("event") or "").strip()
            if event_type == "prepared":
                state["source_unit_count"] = int(event.get("source_unit_count") or 0)
                state["estimated_level_count"] = int(event.get("estimated_level_count") or 0)
                state["source_unit_truncated_count"] = int(event.get("source_unit_truncated_count") or 0)
            elif event_type in {"level_started", "chunk_completed"}:
                state["current_level_index"] = int(event.get("level") or 0)
                state["current_level_chunk_count"] = int(event.get("chunk_count") or 0)
                state["completed_chunk_count"] = int(event.get("completed_chunk_count") or 0)
                state["current_level_completed_chunk_count"] = int(event.get("completed_level_chunk_count") or 0)
            elif event_type == "completed":
                state["completed_chunk_count"] = int(event.get("completed_chunk_count") or state.get("completed_chunk_count") or 0)
                state["level_count"] = int(event.get("level_count") or state.get("level_count") or 0)
            state["updated_at"] = time.time()
            publish_state()
            sync_row()
        try:
            reduction_input = _load_git_reduction_input(entry, str(state["cwd"]))
            state["repo_root"] = str(reduction_input.get("repo_root") or "")
            state["branch"] = str(reduction_input.get("branch") or "")
            state["source_unit_count"] = int(reduction_input.get("source_unit_count") or 0)
            state["source_unit_truncated_count"] = int(reduction_input.get("source_unit_truncated_count") or 0)
            state["updated_at"] = time.time()
            publish_state()
            sync_row()

            reduction_payload = generate_ai_git_commit_draft_hierarchical(
                cwd=str(state["cwd"]) if entry.mode == "local" else None,
                provider_id=provider_id,
                base_url=base_url,
                api_key=api_key,
                model=model,
                style=str(state.get("style") or "summary"),
                include_body=bool(state.get("include_body")),
                extra_providers=extra_providers,
                branch_factor=int(state.get("branch_factor") or 10),
                reduction_input=reduction_input,
                progress_callback=update_progress,
            )
            reduction_result = GitToolReduceResponse.model_validate(reduction_payload)
            state["result"] = reduction_result.model_dump(mode="json")
            state["repo_root"] = reduction_result.inspect.repo_root
            state["branch"] = reduction_result.inspect.branch
            state["source_unit_count"] = reduction_result.reduction.source_unit_count
            state["source_unit_truncated_count"] = reduction_result.reduction.source_unit_truncated_count
            state["level_count"] = reduction_result.reduction.level_count
            state["node_count"] = reduction_result.reduction.node_count
            state["model"] = reduction_result.model or str(state.get("model") or "")
            state["current_level_completed_chunk_count"] = int(state.get("current_level_chunk_count") or 0)

            if bool(state.get("auto_commit")):
                if entry.mode == "local":
                    commit_payload = create_git_commit(
                        str(state["cwd"]),
                        subject=reduction_result.subject,
                        body=list(reduction_result.body),
                        add_all=bool(state.get("add_all")),
                    )
                else:
                    payload, error_response = _fetch_remote_json(
                        entry,
                        "POST",
                        "/git-tools/commit",
                        json_body=GitToolCommitRequest(
                            cwd=str(state["cwd"]),
                            subject=reduction_result.subject,
                            body=list(reduction_result.body),
                            add_all=bool(state.get("add_all")),
                        ).model_dump(),
                        timeout=30,
                    )
                    if error_response is not None:
                        _raise_remote_json_error(error_response)
                    commit_payload = GitToolCommitResponse.model_validate(payload).model_dump()
                state["commit"] = GitToolCommitResponse.model_validate(commit_payload).model_dump(mode="json")

            state["status"] = "completed"
            state["finished_at"] = time.time()
            state["updated_at"] = state["finished_at"]
            publish_state()
            sync_row()
        except Exception as exc:
            state["status"] = "failed"
            state["error_message"] = str(exc)
            state["finished_at"] = time.time()
            state["updated_at"] = state["finished_at"]
            publish_state()
            sync_row()


def _git_reduction_entry_snapshot(entry: UserDevice) -> dict[str, Any]:
    return {
        "entry_id": entry.entry_id,
        "user_id": entry.user_id,
        "device_id": entry.device_id,
        "name": entry.name,
        "mode": entry.mode,
        "server_url": entry.server_url,
        "token": entry.token,
        "is_active": entry.is_active,
        "order_index": entry.order_index,
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
    }


def run_git_reduction_local_job_payload(*, run_id: str, user_id: int) -> dict[str, Any]:
    """Resolve credentials inside the Worker so LocalJobRun never stores secrets."""

    with Session(engine) as session:
        run = session.get(GitReductionRun, run_id)
        user = session.get(User, user_id)
        if run is None or user is None or run.user_id != user_id:
            raise RuntimeError(f"Git reduction business run not found: {run_id}")
        entry = session.get(UserDevice, run.entry_id)
        if entry is None or entry.user_id != user_id or not entry.is_active:
            raise RuntimeError("Git reduction device entry is unavailable")
        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=user,
            provider=run.provider,
            base_url=None,
            api_key=None,
            model=run.model,
        )
        initial_run_payload = _serialize_git_reduction_run(run).model_dump(mode="json")
        entry_snapshot = _git_reduction_entry_snapshot(entry)

    _run_git_reduction_worker(
        user_id=user_id,
        run_id=run_id,
        entry_snapshot=entry_snapshot,
        initial_run_payload=initial_run_payload,
        provider_id=provider_id,
        base_url=base_url,
        api_key=api_key,
        model=resolved_model,
        extra_providers=extra_providers,
    )
    with Session(engine) as session:
        completed = session.get(GitReductionRun, run_id)
        if completed is None:
            raise RuntimeError(f"Git reduction business run disappeared: {run_id}")
        if completed.status == "failed":
            raise RuntimeError(completed.error_message or "Git reduction failed")
        return {
            "run_id": completed.id,
            "status": completed.status,
            "source_unit_count": int(completed.source_unit_count or 0),
            "completed_chunk_count": int(completed.completed_chunk_count or 0),
        }


def start_git_reduction_run_for_entry(
    entry: UserDevice, req: GitToolStartReductionRunRequest, *,
    session: Session, current_user: User,
):
    """Submit for an active, authorized entry; preserve transient-credential routing."""
    try:
        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=current_user,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
        )
    except AiGitCommitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    run = GitReductionRun(
        user_id=current_user.id,
        entry_id=entry.entry_id,
        cwd=req.cwd,
        provider=provider_id,
        model=(resolved_model or "").strip(),
        style=req.style,
        include_body=req.include_body,
        branch_factor=req.branch_factor,
        auto_commit=req.auto_commit,
        add_all=req.add_all,
        status="running",
        created_at=time.time(),
        updated_at=time.time(),
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    serialized_run = _serialize_git_reduction_run(run)
    _store_git_reduction_run_state(current_user.id, serialized_run.model_dump(mode="json"))

    from backend.core.settings import get_settings

    # Explicit connection/key overrides are transient credentials and must not be
    # persisted in LocalJobRun. Keep that compatibility path process-local.
    use_process_local_worker = get_settings().is_test or bool(req.api_key or req.base_url)
    if use_process_local_worker:
        worker = threading.Thread(
            target=_run_git_reduction_worker,
            kwargs={
                "user_id": current_user.id,
                "run_id": run.id,
                "entry_snapshot": _git_reduction_entry_snapshot(entry),
                "initial_run_payload": serialized_run.model_dump(mode="json"),
                "provider_id": provider_id,
                "base_url": base_url,
                "api_key": api_key,
                "model": resolved_model,
                "extra_providers": extra_providers,
            },
            daemon=True,
        )
        worker.start()
    else:
        try:
            submit_local_job(
                job_type="git.reduction",
                user_id=current_user.id,
                payload={"run_id": run.id, "user_id": current_user.id},
            )
        except Exception as exc:
            run.status = "failed"
            run.error_message = f"无法启动本地 Worker：{exc}"
            run.finished_at = time.time()
            run.updated_at = run.finished_at
            session.add(run)
            session.commit()
            raise HTTPException(status_code=503, detail="无法启动 Git 归纳本地任务") from exc
    return serialized_run


def get_git_reduction_run_for_entry(
    entry: UserDevice, run_id: str, *, session: Session, current_user: User,
):
    """Read an authorized entry's run, preserving the test-only cache projection."""
    entry_id = entry.entry_id
    from backend.core.settings import get_settings

    if get_settings().is_test:
        cached = _load_git_reduction_run_state(current_user.id, entry_id, run_id)
        if cached is not None:
            return cached
    run = _get_git_reduction_run_or_404(session, current_user, entry_id, run_id)
    return _serialize_git_reduction_run(run)
