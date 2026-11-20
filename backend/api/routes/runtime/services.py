"""Reloadable device-authenticated HTTP adapter for service management.

Cluster management calls the shared application provider directly, never these
route handlers. Importing this module does not inspect or restart a service.
"""
from fastapi import APIRouter, Depends, Query
from sqlmodel import Session
from backend.core.access.auth import verify_api_token
from backend.core.services import management
from backend.core.services.management import ServiceTokenCreateRequest, ServiceTokenUpdateRequest
from backend.db import get_session

router = APIRouter(dependencies=[Depends(verify_api_token)])
# Compatibility for callers assembling the historical router; app uses LOCAL_APIS.
control_router = router


@router.get('/summary')
def control_get_service_summary(keys: list[str] | None = Query(None), session: Session = Depends(get_session)):
    return management.build_service_summary_response(session, service_keys=keys)


@router.post('/ocr/reset')
def control_reset_ocr_service():
    return management.reset_ocr()


@router.get('/docs')
def control_get_service_docs():
    return management.build_service_docs_response()


@router.get('/tokens')
def control_list_tokens(session: Session = Depends(get_session)):
    return management.list_tokens(session)


@router.post('/tokens')
def control_create_token(req: ServiceTokenCreateRequest, session: Session = Depends(get_session)):
    return management.create_token(req, session)


@router.get('/tokens/{token_id}/reveal')
def control_reveal_token(token_id: str, session: Session = Depends(get_session)):
    return management.reveal_token(token_id, session)


@router.patch('/tokens/{token_id}')
def control_update_token(token_id: str, req: ServiceTokenUpdateRequest, session: Session = Depends(get_session)):
    return management.update_token(token_id, req, session)


@router.delete('/tokens/{token_id}')
def control_delete_token(token_id: str, session: Session = Depends(get_session)):
    return management.delete_token(token_id, session)
