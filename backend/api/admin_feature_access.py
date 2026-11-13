from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_superuser
from backend.core.access.feature_access import (
    FEATURE_ACCESS_SUBJECT_ANONYMOUS,
    FEATURE_ACCESS_SUBJECT_USER,
    build_feature_access_admin_subject_context,
    bump_feature_access_revision,
    get_feature_access_revision,
    load_feature_access_registry,
    move_feature_directory_node,
    save_feature_access_policy_overrides,
    serialize_feature_access_registry,
)
from backend.core.access.feature_access_events import broadcast_feature_access_revision
from backend.db import get_session
from backend.models import User


router = APIRouter(
    tags=["admin-feature-access"],
    dependencies=[Depends(get_current_active_superuser)],
)


class FeatureAccessPolicyUpdateRequest(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict)
    apply_to_descendants: str | None = None


def _validate_subtree_intent(payload: FeatureAccessPolicyUpdateRequest) -> None:
    key = payload.apply_to_descendants
    if key is not None and (key not in load_feature_access_registry().node_map
                            or payload.overrides.get(key) not in {"allow", "hidden", "deny"}):
        raise HTTPException(status_code=400, detail="应用到子节点需要合法的节点及权限值")


class FeatureDirectoryMoveRequest(BaseModel):
    key: str
    target_key: str
    position: Literal['before', 'after', 'inside']


@router.post('/directory/move')
def move_feature_directory(
    payload: FeatureDirectoryMoveRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    try:
        move_feature_directory_node(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    revision = bump_feature_access_revision(session)
    background_tasks.add_task(broadcast_feature_access_revision, revision)
    return {'success': True, 'revision': revision}


def _get_target_user_or_404(session: Session, user_id: int) -> User:
    user = session.exec(select(User).where(User.id == user_id)).first()
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    return user


@router.get("/registry")
def get_feature_access_registry():
    return serialize_feature_access_registry(load_feature_access_registry())


@router.get("/subjects/anonymous")
def get_anonymous_feature_access_context(
    session: Session = Depends(get_session),
):
    return build_feature_access_admin_subject_context(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_ANONYMOUS,
    )


@router.put("/subjects/anonymous")
def update_anonymous_feature_access_context(
    payload: FeatureAccessPolicyUpdateRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_superuser),
):
    _validate_subtree_intent(payload)
    save_feature_access_policy_overrides(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_ANONYMOUS,
        overrides=payload.overrides,
        apply_to_descendants=payload.apply_to_descendants,
        updated_by_user_id=current_user.id,
    )
    revision = get_feature_access_revision(session)
    background_tasks.add_task(broadcast_feature_access_revision, revision)
    payload = build_feature_access_admin_subject_context(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_ANONYMOUS,
    )
    payload['navigation_revision'] = revision
    return payload


@router.get("/subjects/users/{user_id}")
def get_user_feature_access_context(
    user_id: int,
    session: Session = Depends(get_session),
):
    user = _get_target_user_or_404(session, user_id)
    return build_feature_access_admin_subject_context(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_USER,
        subject_user=user,
    )


@router.put("/subjects/users/{user_id}")
def update_user_feature_access_context(
    user_id: int,
    payload: FeatureAccessPolicyUpdateRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_superuser),
):
    user = _get_target_user_or_404(session, user_id)
    _validate_subtree_intent(payload)
    save_feature_access_policy_overrides(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_USER,
        subject_user_id=user.id,
        overrides=payload.overrides,
        apply_to_descendants=payload.apply_to_descendants,
        updated_by_user_id=current_user.id,
    )
    revision = get_feature_access_revision(session)
    background_tasks.add_task(broadcast_feature_access_revision, revision)
    payload = build_feature_access_admin_subject_context(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_USER,
        subject_user=user,
    )
    payload['navigation_revision'] = revision
    return payload
