"""Public schemas namespace; each definition has exactly one domain owner.

Existing HTTP callers keep the same exported classes and JSON schemas.
"""
from typing import Optional, List, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field

from .common import PublicResourceId as PublicResourceId
from .access import Token as Token
from .access import TokenRefresh as TokenRefresh
from .access import UserCreate as UserCreate
from .access import UserRead as UserRead
from .access import AccountUserOption as AccountUserOption
from .access import AccountUserOptionsResponse as AccountUserOptionsResponse
from .access import AdminAccountRead as AdminAccountRead
from .access import UserLogin as UserLogin
from .devices import DeviceBase as DeviceBase
from .devices import DeviceCreate as DeviceCreate
from .devices import DeviceRead as DeviceRead
from .devices import DeviceUpdate as DeviceUpdate
from .devices import UserDeviceBase as UserDeviceBase
from .devices import UserDeviceCreate as UserDeviceCreate
from .devices import UserDeviceRead as UserDeviceRead
from .devices import UserDeviceTokenRead as UserDeviceTokenRead
from .devices import UserDeviceUpdate as UserDeviceUpdate
from .notes import NoteCreate as NoteCreate
from .notes import NoteUpdate as NoteUpdate
from .notes import NoteRead as NoteRead
from .notes import NoteListRead as NoteListRead
from .notes import NoteCategoryPaletteItem as NoteCategoryPaletteItem
from .notes import NoteCategoryPaletteResponse as NoteCategoryPaletteResponse
from .notes import NoteCategoryPaletteUpdateRequest as NoteCategoryPaletteUpdateRequest
from .notes import NoteCategoryMergeRequest as NoteCategoryMergeRequest
from .notes import NoteTypePaletteItem as NoteTypePaletteItem
from .notes import NoteTypePaletteResponse as NoteTypePaletteResponse
from .notes import NoteTypePaletteUpdateRequest as NoteTypePaletteUpdateRequest
from .notes import NoteTypeMergeRequest as NoteTypeMergeRequest
from .notes import NoteFilterRule as NoteFilterRule
from .notes import NoteQueryScope as NoteQueryScope
from .notes import NoteQueryRequest as NoteQueryRequest
from .notes import EdgeCreate as EdgeCreate
from .notes import EdgeRead as EdgeRead
from .notes import GraphData as GraphData
from .notes import NoteQueryResponse as NoteQueryResponse
from .notes import NoteTimePointExpr as NoteTimePointExpr
from .notes import NoteProgramMatcher as NoteProgramMatcher
from .notes import NoteProgramRule as NoteProgramRule
from .notes import NoteProgramChannel as NoteProgramChannel
from .notes import NoteProgramChannels as NoteProgramChannels
from .notes import NoteProgramExecutor as NoteProgramExecutor
from .notes import NoteProgramResultOptions as NoteProgramResultOptions
from .notes import NoteProgramRequest as NoteProgramRequest
from .notes import NoteProgramResponse as NoteProgramResponse
from .notes import NoteCalendarSummaryBucketRequest as NoteCalendarSummaryBucketRequest
from .notes import NoteCalendarSummaryRequest as NoteCalendarSummaryRequest
from .notes import NoteCalendarSummaryBucketResponse as NoteCalendarSummaryBucketResponse
from .notes import NoteCalendarSummaryResponse as NoteCalendarSummaryResponse
from .notes import NoteBatchPatch as NoteBatchPatch
from .notes import NoteBatchUpdateRequest as NoteBatchUpdateRequest
from .notes import NoteBatchUpdateResponse as NoteBatchUpdateResponse
from .notes import AiNoteCategorizeRequest as AiNoteCategorizeRequest
from .notes import AiNoteCategorizeResponse as AiNoteCategorizeResponse

__all__ = ['PublicResourceId', 'Token', 'TokenRefresh', 'UserCreate', 'UserRead', 'AccountUserOption', 'AccountUserOptionsResponse', 'AdminAccountRead', 'UserLogin', 'DeviceBase', 'DeviceCreate', 'DeviceRead', 'DeviceUpdate', 'UserDeviceBase', 'UserDeviceCreate', 'UserDeviceRead', 'UserDeviceTokenRead', 'UserDeviceUpdate', 'NoteCreate', 'NoteUpdate', 'NoteRead', 'NoteListRead', 'NoteCategoryPaletteItem', 'NoteCategoryPaletteResponse', 'NoteCategoryPaletteUpdateRequest', 'NoteCategoryMergeRequest', 'NoteTypePaletteItem', 'NoteTypePaletteResponse', 'NoteTypePaletteUpdateRequest', 'NoteTypeMergeRequest', 'NoteFilterRule', 'NoteQueryScope', 'NoteQueryRequest', 'EdgeCreate', 'EdgeRead', 'GraphData', 'NoteQueryResponse', 'NoteTimePointExpr', 'NoteProgramMatcher', 'NoteProgramRule', 'NoteProgramChannel', 'NoteProgramChannels', 'NoteProgramExecutor', 'NoteProgramResultOptions', 'NoteProgramRequest', 'NoteProgramResponse', 'NoteCalendarSummaryBucketRequest', 'NoteCalendarSummaryRequest', 'NoteCalendarSummaryBucketResponse', 'NoteCalendarSummaryResponse', 'NoteBatchPatch', 'NoteBatchUpdateRequest', 'NoteBatchUpdateResponse', 'AiNoteCategorizeRequest', 'AiNoteCategorizeResponse']
