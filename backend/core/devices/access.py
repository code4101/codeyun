"""User-owned device-entry lookup shared by HTTP and background jobs.

Ownership and active-state errors remain identical for every caller. Feature
permissions, where required, are still applied by the calling application.
"""
from fastapi import HTTPException
from sqlmodel import Session
from backend.models import User, UserDevice


def get_entry_or_404(session: Session, current_user: User, entry_id: str) -> UserDevice:
    entry = session.get(UserDevice, entry_id)
    if not entry or entry.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Device entry not found")
    if not entry.is_active:
        raise HTTPException(status_code=400, detail="Device entry is inactive")
    return entry
