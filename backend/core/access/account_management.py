"""Stable account application boundary shared by HTTP and internal queries.

Callers enforce access control. Transactions, password hashing and permission
revision changes retain their original order. Mutations report revisions through
an explicit callback; the HTTP owner queues broadcasts after its response.
Importing this module starts no service; it is not part of API hot replacement.
"""
import time
from typing import Callable, Optional
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select, func
from sqlalchemy.exc import IntegrityError
from backend.core.access.auth import get_password_hash
from backend.core.access.feature_access import bump_feature_access_revision
from backend.models import User

class ResetAccountPasswordRequest(BaseModel):
    password: str


class CreateAccountRequest(BaseModel):
    username: str
    password: str
    nickname: str = ""
    admin_note: str = ""
    is_superuser: bool = False
    is_active: bool = True
    email: Optional[str] = None
    phone: Optional[str] = None


class UpdateAccountProfileRequest(BaseModel):
    nickname: str
    admin_note: str = ""
    is_superuser: bool
    is_active: bool = True
    password: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None

def list_accounts(session: Session):
    statement = (
        select(User)
        .order_by(User.is_superuser.desc(), User.created_at.asc(), User.id.asc())
    )
    return session.exec(statement).all()


def read_account_password(user_id: int, session: Session) -> str:
    """Read a single account's password after the caller authorizes disclosure."""
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    return user.password_plain


def create_account(
    payload: CreateAccountRequest,
    session: Session,
):
    username = payload.username.strip()
    if username == "":
        raise HTTPException(status_code=400, detail="账号不能为空")
    if payload.password == "":
        raise HTTPException(status_code=400, detail="密码不能为空")

    existing_user = session.exec(select(User).where(User.username == username)).first()
    if existing_user is not None:
        raise HTTPException(status_code=400, detail="账号已存在")

    user = User(
        username=username,
        nickname=payload.nickname.strip(),
        admin_note=payload.admin_note.strip(),
        email=(payload.email or "").strip() or None,
        phone=(payload.phone or "").strip() or None,
        hashed_password=get_password_hash(payload.password),
        password_plain=payload.password,
        is_superuser=payload.is_superuser,
        is_active=payload.is_active,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def reset_account_password(
    user_id: int,
    payload: ResetAccountPasswordRequest,
    session: Session,
):
    if payload.password == "":
        raise HTTPException(status_code=400, detail="密码不能为空")

    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")

    user.hashed_password = get_password_hash(payload.password)
    user.password_plain = payload.password
    user.updated_at = time.time()
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def update_account_profile(
    user_id: int,
    payload: UpdateAccountProfileRequest,
    notify_access_change: Callable[[str], None],
    session: Session,
):
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    access_identity_changed = (
        bool(user.is_superuser) != bool(payload.is_superuser)
        or bool(user.is_active) != bool(payload.is_active)
    )

    if user.is_superuser and not payload.is_superuser:
        superuser_count = session.exec(
            select(func.count()).select_from(User).where(User.is_superuser == True)
        ).one()
        if superuser_count <= 1:
            raise HTTPException(status_code=400, detail="至少保留一个超级管理员账号")

    user.nickname = payload.nickname.strip()
    user.admin_note = payload.admin_note.strip()
    user.is_superuser = payload.is_superuser
    user.is_active = payload.is_active
    if payload.password is not None and payload.password != "":
        user.hashed_password = get_password_hash(payload.password)
        user.password_plain = payload.password
    user.email = (payload.email or "").strip() or None
    user.phone = (payload.phone or "").strip() or None
    user.updated_at = time.time()
    session.add(user)
    session.commit()
    session.refresh(user)
    if access_identity_changed:
        revision = bump_feature_access_revision(session)
        notify_access_change(revision)
    return user


def delete_account(
    user_id: int,
    notify_access_change: Callable[[str], None],
    session: Session,
):
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")

    if user.is_superuser:
        superuser_count = session.exec(
            select(func.count()).select_from(User).where(User.is_superuser == True)
        ).one()
        if superuser_count <= 1:
            raise HTTPException(status_code=400, detail="至少保留一个超级管理员账号")

    try:
        session.delete(user)
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=400, detail="该账号下存在关联数据，无法直接删除")

    revision = bump_feature_access_revision(session)
    notify_access_change(revision)
    return {"success": True, "revision": revision}


