"""Serve the owner's footprint report from the host data directory."""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session

from backend.core.access.auth import get_current_active_user
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.core.settings import Settings, get_settings
from backend.db import get_session
from backend.models import User


router = APIRouter()
Sensitivity = Literal['low', 'medium', 'high']


class SeedIdentifier(BaseModel):
    id: str
    kind: str
    value: str
    sensitivity: Sensitivity
    uniqueness: Literal['strong', 'weak']


class TimelineNode(BaseModel):
    id: str
    stage: str
    org: str
    start: str
    end: str
    confidence: Literal['known', 'derived', 'unknown']
    basis: str


class CollectionAdapter(BaseModel):
    id: str
    name: str
    dimension: str
    tool: str
    status: Literal['todo', 'running', 'done', 'skipped']
    note: str


class Finding(BaseModel):
    id: str
    adapterId: str
    field: str
    value: str
    sourceUrl: str | None = None
    sensitivity: Sensitivity
    collectedAt: str | None = None


class DerivedBirthYear(BaseModel):
    from_: int = Field(alias='from')
    to: int
    basis: str


class FootprintReport(BaseModel):
    seedIdentifiers: list[SeedIdentifier]
    timelineNodes: list[TimelineNode]
    collectionAdapters: list[CollectionAdapter]
    findings: list[Finding]
    derivedBirthYear: DerivedBirthYear


@router.get('', response_model=FootprintReport)
def get_report(
    response: Response,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FootprintReport:
    ensure_feature_access(session, feature_key='notes.digital-footprint', current_user=current_user)
    path = Path(settings.data_dir) / 'digital-footprint' / 'report.json'
    try:
        report = FootprintReport.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        raise HTTPException(404, '尚无数字足迹报告') from None
    except (OSError, ValidationError):
        raise HTTPException(503, '数字足迹报告暂不可用') from None
    response.headers['Cache-Control'] = 'private, no-store'
    return report
