"""Unified resource metadata for explorers; content stays behind provider APIs."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session
from backend.core.access.auth import get_current_active_user
from backend.core.resources.catalog import list_owned_resources, resolve_resource
from backend.core.resources.account_usage import AccountUsage, measure_account_usage, summarize_account_usage
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.db import get_session
from backend.models import User

router = APIRouter()
ACCOUNT_USAGE_MEDIA_TYPE = 'application/vnd.codeyun.account-usage-snapshot+json'
ACCOUNT_USAGE_MAX_BYTES = 64 * 1024

@router.get('/account-usage', response_model=AccountUsage)
def account_usage(request: Request, session: Session = Depends(get_session),
                  user: User = Depends(get_current_active_user)) -> AccountUsage | JSONResponse:
    """The authenticated account only; callers cannot select another owner."""
    measurement = measure_account_usage(session, user.id)
    if accepts_local_gateway_snapshot(request, ACCOUNT_USAGE_MEDIA_TYPE):
        snapshot = measurement.model_dump()
        # Retained bytes are a subset of the measured bytes. Check the upper bound
        # for all sums before handing the measurement to a JavaScript reader.
        total = sum(category.file_bytes + sum(part.bytes for part in category.parts)
                    for category in measurement.categories)
        if uses_safe_json_numbers(total) and uses_safe_json_numbers(snapshot):
            response = JSONResponse(snapshot, media_type=ACCOUNT_USAGE_MEDIA_TYPE,
                                    headers={'Cache-Control': 'private, no-store'})
            if len(response.body) <= ACCOUNT_USAGE_MAX_BYTES:
                return response
    return summarize_account_usage(measurement)


@router.get('')
def resources(after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
              session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    rows = list_owned_resources(session, user.id, after=after, limit=limit)
    return {'items': rows, 'next': rows[-1]['id'] if len(rows) == limit else None}


@router.get('/{resource_id}')
def resource(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    result = resolve_resource(session, resource_id, user)
    if result is None:
        raise HTTPException(404, '资源不存在')
    return result
