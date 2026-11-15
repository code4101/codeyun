"""Replaceable reader identity HTTP adapter; locks and PDF reads stay shared."""
from fastapi import APIRouter, Depends
from sqlmodel import Session
from backend.core.access.auth import get_optional_current_user_from_token
from backend.db import get_session
from backend.models import User
from backend.core.library import reader_resources
from backend.core.library.reader_resources import ReaderResourceReference, ReaderTab

router = APIRouter()

@router.get('/resources/{resource_id}', response_model=ReaderTab)
def resolve_reader_resource(resource_id: int, session: Session = Depends(get_session),
                            user: User | None = Depends(get_optional_current_user_from_token)):
    """编号决定阅读器类型；内容权限仍由资源所属模块检查。"""
    return reader_resources.resolve_reader_resource(resource_id, session, user)

@router.post('/resources', response_model=ReaderTab)
def identify_reader_resource(tab: ReaderResourceReference, session: Session = Depends(get_session),
                             user: User | None = Depends(get_optional_current_user_from_token)):
    """为可访问资源取得稳定编号，不接收或保存工作台现场。"""
    return reader_resources.identify_reader_resource(tab, session, user)
