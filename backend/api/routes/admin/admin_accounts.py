"""Replaceable account HTTP adapter; state and transactions stay in core.access."""
from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlmodel import Session
from backend.db import get_session
from backend.core.access.auth import get_current_active_superuser
from backend.core.access import account_management as accounts
from backend.core.access.account_management import (
    CreateAccountRequest, ResetAccountPasswordRequest, UpdateAccountProfileRequest,
)
from backend.core.access.feature_access_events import broadcast_feature_access_revision
from backend.schemas import AdminAccountRead

router = APIRouter(tags=['admin'], dependencies=[Depends(get_current_active_superuser)],
                   responses={404: {'description': 'Not found'}})

@router.get('', response_model=List[AdminAccountRead])
def list_accounts(response: Response, include_password: bool = True, session: Session = Depends(get_session)):
    # Keep the original list projection for older clients.
    response.headers['Cache-Control'] = 'no-store'
    rows = accounts.list_accounts(session=session)
    if include_password:
        return rows
    return [AdminAccountRead.model_validate(row).model_copy(update={'password_plain': ''}) for row in rows]

@router.post('', response_model=AdminAccountRead)
def create_account(payload: CreateAccountRequest, session: Session = Depends(get_session)):
    return accounts.create_account(payload=payload, session=session)

@router.post('/{user_id}/password', response_model=AdminAccountRead)
def reset_account_password(user_id: int, payload: ResetAccountPasswordRequest,
                           session: Session = Depends(get_session)):
    return accounts.reset_account_password(user_id=user_id, payload=payload, session=session)

@router.get('/{user_id}/password', response_model=dict[str, str])
def read_account_password(user_id: int, response: Response, session: Session = Depends(get_session)):
    response.headers['Cache-Control'] = 'no-store'
    return {'password_plain': accounts.read_account_password(user_id=user_id, session=session)}

@router.post('/{user_id}/profile', response_model=AdminAccountRead)
def update_account_profile(user_id: int, payload: UpdateAccountProfileRequest,
                           background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    return accounts.update_account_profile(user_id=user_id, payload=payload, session=session,
        notify_access_change=lambda revision: background_tasks.add_task(broadcast_feature_access_revision, revision))

@router.delete('/{user_id}')
def delete_account(user_id: int, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    return accounts.delete_account(user_id=user_id, session=session,
        notify_access_change=lambda revision: background_tasks.add_task(broadcast_feature_access_revision, revision))
