from typing import Optional, List, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field

PublicResourceId = int | str


class Token(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    access_token: str
    token_type: str
    refresh_token: Optional[str] = None

class TokenRefresh(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    refresh_token: str

class UserCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    username: str
    nickname: Optional[str] = None
    phone: Optional[str] = None
    password: str
    email: Optional[str] = None
    is_active: bool = True

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    nickname: str
    avatar_url: Optional[str] = None
    password_needs_reset: Optional[bool] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    is_active: bool
    is_superuser: bool


class AccountUserOption(BaseModel):
    id: int
    username: str
    nickname: str = ""


class AccountUserOptionsResponse(BaseModel):
    users: List[AccountUserOption]


class AdminAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    nickname: str
    admin_note: str
    email: Optional[str] = None
    phone: Optional[str] = None
    password_plain: str
    is_active: bool
    is_superuser: bool
    created_at: float

class UserLogin(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    username: str
    password: str

# Device Schemas
class DeviceBase(BaseModel):
    name: str
    type: str = "RemoteDevice"
    server_url: Optional[str] = None
    api_token: Optional[str] = None # Only for admin/local use
    order_index: int = 0

class DeviceCreate(DeviceBase):
    pass

class DeviceRead(DeviceBase):
    id: str
    created_at: float
    updated_at: float

class DeviceUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: Optional[str] = None
    server_url: Optional[str] = None
    api_token: Optional[str] = None
    order_index: Optional[int] = None

# UserDevice Schemas
class UserDeviceBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: int
    device_id: str
    mode: Literal["local", "remote"]
    alias: Optional[str] = None
    name: Optional[str] = None
    server_url: Optional[str] = None
    is_active: bool = True
    
class UserDeviceCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    mode: Literal["local", "remote"]
    device_id: Optional[str] = None
    token: str
    alias: Optional[str] = None
    name: Optional[str] = None
    server_url: Optional[str] = None

class UserDeviceRead(UserDeviceBase):
    created_at: float
    updated_at: float
    device: Optional[DeviceRead] = None

class UserDeviceTokenRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    token: str

class UserDeviceUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    token: Optional[str] = None
    alias: Optional[str] = None
    is_active: Optional[bool] = None
    name: Optional[str] = None
    server_url: Optional[str] = None

# Note Schemas
class NoteCreate(BaseModel):
    title: str = "Untitled"
    content: str = ""
    format_type: Literal["html", "markdown", "plate"] = "html"
    weight: int = 0
    start_at: Optional[float] = None
    node_type: Optional[str] = "note"
    note_types: List[Dict[str, Any]] = Field(default_factory=list)
    note_categories: List[Dict[str, Any]] = Field(default_factory=list)
    primary_category: Optional[str] = None
    note_form: Optional[str] = "note"
    note_kind: Optional[str] = "note"
    note_scene: Optional[str] = "note"
    node_status: Optional[str] = "idea"
    lifecycle_stage: Optional[str] = "idea"
    color: Optional[str] = None
    weight_mode: Optional[str] = None
    private_level: int = 0
    custom_fields: Optional[List[List[Any]]] = []
    completion_progress_expr: Optional[str] = None

class NoteUpdate(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    expected_fields: Optional[Dict[str, Any]] = None
    mutation_id: Optional[str] = Field(default=None, max_length=128)
    client_instance_id: Optional[str] = Field(default=None, max_length=128)
    title: Optional[str] = None
    content: Optional[str] = None
    format_type: Optional[Literal["html", "markdown", "plate"]] = None
    weight: Optional[int] = None
    start_at: Optional[float] = None
    node_type: Optional[str] = None
    note_types: Optional[List[Dict[str, Any]]] = None
    note_categories: Optional[List[Dict[str, Any]]] = None
    primary_category: Optional[str] = None
    note_form: Optional[str] = None
    note_kind: Optional[str] = None
    note_scene: Optional[str] = None
    node_status: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    color: Optional[str] = None
    weight_mode: Optional[str] = None
    private_level: Optional[int] = None
    custom_fields: Optional[List[List[Any]]] = None
    completion_progress_expr: Optional[str] = None

class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: PublicResourceId
    numeric_id: Optional[int] = None
    user_id: int
    title: str
    format_type: Literal["html", "markdown", "plate"] = "html"
    content: str
    version: int = 1
    weight: int = 0
    start_at: float
    created_at: float
    updated_at: float
    deleted_at: Optional[float] = None
    deleted_by_user_id: Optional[int] = None
    node_type: Optional[str] = None
    note_types: List[Dict[str, Any]] = Field(default_factory=list)
    note_categories: List[Dict[str, Any]] = Field(default_factory=list)
    primary_category: Optional[str] = None
    note_form: Optional[str] = None
    note_kind: Optional[str] = None
    note_scene: Optional[str] = None
    node_status: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    color: Optional[str] = None
    weight_mode: Optional[str] = None
    private_level: int = 0
    custom_fields: List[List[Any]] = []
    completion_progress_expr: Optional[str] = None
    completion_progress: Optional[float] = None
    can_edit: bool = False
    
    inherited_fields: Optional[Dict[str, List[List[Any]]]] = None 
    history: List[dict] = []
    edge_count: int = 0
    out_degree: int = 0

class NoteListRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: PublicResourceId
    numeric_id: Optional[int] = None
    user_id: int
    title: str
    format_type: Literal["html", "markdown", "plate"] = "html"
    version: int = 1
    weight: int = 0
    node_type: Optional[str] = None
    note_types: List[Dict[str, Any]] = Field(default_factory=list)
    note_categories: List[Dict[str, Any]] = Field(default_factory=list)
    primary_category: Optional[str] = None
    note_form: Optional[str] = None
    note_kind: Optional[str] = None
    note_scene: Optional[str] = None
    node_status: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    color: Optional[str] = None
    weight_mode: Optional[str] = None
    private_level: int = 0
    custom_fields: List[List[Any]] = []
    completion_progress_expr: Optional[str] = None
    completion_progress: Optional[float] = None
    can_edit: bool = False
    created_at: float
    updated_at: float
    start_at: float
    deleted_at: Optional[float] = None
    deleted_by_user_id: Optional[int] = None
    history: List[dict] = []


class NoteCategoryPaletteItem(BaseModel):
    key: str
    label: str
    color: Optional[str] = None
    description: Optional[str] = None
    order: int = 0
    builtin: bool = False
    source: Literal["builtin", "custom", "legacy", "import"] = "custom"
    generated_from_color: Optional[str] = None
    usage_count: float = 0


class NoteCategoryPaletteResponse(BaseModel):
    items: List[NoteCategoryPaletteItem] = Field(default_factory=list)


class NoteCategoryPaletteUpdateRequest(BaseModel):
    items: List[NoteCategoryPaletteItem] = Field(default_factory=list)


class NoteCategoryMergeRequest(BaseModel):
    source_key: str
    target_key: str


# Backward-compatible aliases for historical naming.
NoteTypePaletteItem = NoteCategoryPaletteItem
NoteTypePaletteResponse = NoteCategoryPaletteResponse
NoteTypePaletteUpdateRequest = NoteCategoryPaletteUpdateRequest
NoteTypeMergeRequest = NoteCategoryMergeRequest

class NoteFilterRule(BaseModel):
    field: str
    op: Literal["eq", "neq", "in", "not_in", "contains", "not_contains", "regex_search", "gte", "lte", "between"]
    value: Optional[Any] = None
    values: List[Any] = Field(default_factory=list)

class NoteQueryScope(BaseModel):
    mode: Literal["all", "planetary", "satellite"] = "all"
    seed_note_id: Optional[PublicResourceId] = None

class NoteQueryRequest(BaseModel):
    scope: NoteQueryScope = Field(default_factory=NoteQueryScope)
    rules: List[NoteFilterRule] = Field(default_factory=list)
    order_by: str = "updated_at"
    order_desc: bool = True
    skip: int = 0
    limit: int = 1000
    include_edges: bool = True

# Edge Schemas
class EdgeCreate(BaseModel):
    source_id: PublicResourceId
    target_id: PublicResourceId
    label: Optional[str] = None

class EdgeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: int
    source_id: PublicResourceId
    target_id: PublicResourceId
    label: Optional[str]
    created_at: float

class GraphData(BaseModel):
    nodes: List[NoteListRead]
    edges: List[EdgeRead]

class NoteQueryResponse(BaseModel):
    nodes: List[NoteListRead]
    edges: List[EdgeRead]
    total_nodes: int
    total_edges: int


class NoteTimePointExpr(BaseModel):
    kind: Literal["absolute", "relative"] = "absolute"
    value: Optional[float] = None
    unit: Literal["day", "week", "month", "year"] = "month"
    offset: int = 0
    boundary: Literal["start", "end"] = "start"


class NoteProgramMatcher(BaseModel):
    kind: Literal["all", "none", "id", "field", "title_contains", "full_text_contains", "seed", "depth", "relative_month_window"]
    ids: List[PublicResourceId] = Field(default_factory=list)
    field: Optional[str] = None
    op: Optional[Literal["eq", "neq", "in", "not_in", "contains", "not_contains", "regex_search", "gte", "lte", "between"]] = None
    value: Optional[Any] = None
    values: List[Any] = Field(default_factory=list)
    ignore_case: bool = True
    min_depth: int = 0
    max_depth: Optional[int] = None
    start_month_offset: int = -1
    end_month_offset: int = 1
    time_value: Optional[NoteTimePointExpr] = None
    time_values: List[NoteTimePointExpr] = Field(default_factory=list)


class NoteProgramRule(BaseModel):
    action: Literal["include", "exclude", "filter"]
    matcher: NoteProgramMatcher


class NoteProgramChannel(BaseModel):
    default: bool = False
    rules: List[NoteProgramRule] = Field(default_factory=list)


class NoteProgramChannels(BaseModel):
    select: NoteProgramChannel = Field(default_factory=NoteProgramChannel)
    expand: NoteProgramChannel = Field(default_factory=NoteProgramChannel)


class NoteProgramExecutor(BaseModel):
    kind: Literal["scan", "component"] = "scan"
    seed_ids: List[PublicResourceId] = Field(default_factory=list)
    mode: Literal["planetary", "satellite"] = "planetary"
    max_depth: Optional[int] = None


class NoteProgramResultOptions(BaseModel):
    include_edges: bool = True
    include_custom_fields: bool = True
    order_by: str = "updated_at"
    order_desc: bool = True
    skip: int = 0
    limit: int = 1000


class NoteProgramRequest(BaseModel):
    executor: NoteProgramExecutor = Field(default_factory=NoteProgramExecutor)
    program: NoteProgramChannels = Field(default_factory=NoteProgramChannels)
    result: NoteProgramResultOptions = Field(default_factory=NoteProgramResultOptions)


class NoteProgramResponse(BaseModel):
    nodes: List[NoteListRead]
    edges: List[EdgeRead]
    total_nodes: int
    total_edges: int


class NoteCalendarSummaryBucketRequest(BaseModel):
    # 加载更多时排除已展示项；total_nodes 仍统计全部合格节点。
    exclude_ids: List[int | str] = Field(default_factory=list)
    key: str
    start_at: float
    end_at: float
    mode: Literal["year", "volume", "era"] = "year"
    limit: int = 100


class NoteCalendarSummaryRequest(BaseModel):
    min_weight: float = 0  # 零权重参与补足名额，负权重默认不纳入。
    query: NoteProgramRequest
    buckets: List[NoteCalendarSummaryBucketRequest] = Field(default_factory=list)
    include_flat_nodes: bool = True
    compact: bool = False  # 日历预览不携带业务自定义属性与历史记录。


class NoteCalendarSummaryBucketResponse(BaseModel):
    key: str
    total_nodes: int
    nodes: List[NoteListRead]


class NoteCalendarSummaryResponse(BaseModel):
    buckets: List[NoteCalendarSummaryBucketResponse]
    nodes: List[NoteListRead]
    total_nodes: int


class NoteBatchPatch(BaseModel):
    private_level: Optional[int] = None
    weight: Optional[int] = None
    weight_delta: Optional[int] = None
    note_categories: Optional[List[Dict[str, Any]]] = None
    primary_category: Optional[str] = None
    note_form: Optional[str] = None
    lifecycle_stage: Optional[str] = None


class NoteBatchUpdateRequest(BaseModel):
    ids: List[PublicResourceId] = Field(default_factory=list)
    patch: NoteBatchPatch = Field(default_factory=NoteBatchPatch)


class NoteBatchUpdateResponse(BaseModel):
    updated_count: int
    notes: List[NoteListRead]


class AiNoteCategorizeRequest(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


class AiNoteCategorizeResponse(BaseModel):
    app: str
    provider: str
    model: str
    summary: str
    note: NoteRead
