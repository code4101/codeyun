from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


_SHEET_DOCUMENT_ID_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"


def generate_sheet_document_id(length: int = 12) -> str:
    return "".join(secrets.choice(_SHEET_DOCUMENT_ID_ALPHABET) for _ in range(length))

# --- User Models ---

class User(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    nickname: str = Field(default="")
    admin_note: str = Field(default="")
    email: Optional[str] = Field(default=None, index=True)
    phone: Optional[str] = Field(default=None, index=True)
    hashed_password: str
    password_plain: str = Field(default="未知")
    is_active: bool = Field(default=True)
    is_superuser: bool = Field(default=False)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

# --- Device Models ---
class GraphResource(SQLModel, table=True):
    """PG user-space entries. Public ID belongs to the global registry, never to an owner.

    Content and revision commit atomically; original imports remain available after
    format upgrades. Soft deletion reserves IDs and prevents stale editors recreating files.
    """
    __table_args__ = (UniqueConstraint('owner_id', 'parent_id', 'name_key'),)
    id: int = Field(primary_key=True, foreign_key='resourceidentity.id')
    owner_id: int = Field(foreign_key='user.id', index=True)
    kind: str
    title: str
    name_key: Optional[str] = Field(default=None)
    parent_id: int = Field(default=0, index=True)
    revision: int = 0
    content: bytes = Field(default=b'', sa_column=Column(LargeBinary, nullable=False))
    original: bytes = Field(default=b'', sa_column=Column(LargeBinary, nullable=False))
    deleted: bool = False
    updated_at: float = Field(default_factory=time.time)

# Removed global Device table as it is no longer used.
# UserDevice now contains all necessary information for connection and configuration.

class UserDevice(SQLModel, table=True):
    """
    User-owned connection entry to a device.
    Multiple entries may point at the same physical device_id.
    """
    __tablename__ = "userdeviceentry"
    __table_args__ = {'extend_existing': True}

    entry_id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    device_id: str = Field(index=True)

    name: str
    mode: str = Field(default="remote", index=True)  # 'local' or 'remote'
    server_url: Optional[str] = Field(
        default=None,
        sa_column=Column("url", String, nullable=True),
    )
    token: str

    is_active: bool = Field(default=True)
    order_index: int = Field(default=0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class DeviceFile(SQLModel, table=True):
    """
    Track a logical file on a device, even if it later moves, renames, or
    temporarily loses a concrete path match.
    """
    __tablename__ = "devicefile"
    __table_args__ = (
        UniqueConstraint("device_id", "absolute_path", name="uq_devicefile_device_path"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    device_id: str = Field(index=True)
    absolute_path: Optional[str] = Field(default=None, index=True)
    last_known_path: Optional[str] = Field(default=None, index=True)
    content_hash: Optional[str] = Field(default=None, index=True)
    hash_algorithm: str = Field(default="sha256")
    visual_hash: Optional[str] = Field(default=None)
    visual_hash_algorithm: str = Field(default="dhash-8")
    file_size: Optional[int] = Field(default=None, index=True)
    modified_at_ms: Optional[int] = Field(default=None, index=True)
    duration_ms: Optional[int] = Field(default=None, index=True)
    width_px: Optional[int] = Field(default=None)
    height_px: Optional[int] = Field(default=None)
    media_kind: Optional[str] = Field(default=None, index=True)
    mime_type: Optional[str] = Field(default=None)
    match_status: str = Field(default="matched", index=True)
    cover_path: Optional[str] = Field(default=None)
    cover_mime_type: Optional[str] = Field(default=None)
    cover_source: Optional[str] = Field(default=None, index=True)
    cover_updated_at: Optional[float] = None
    weight: int = Field(default=0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    last_seen_at: Optional[float] = None
    hash_updated_at: Optional[float] = None
    visual_hash_updated_at: Optional[float] = None

# --- Task Models ---

class Task(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    id: str = Field(primary_key=True)
    name: str
    command: str
    cwd: Optional[str] = None
    
    description: Optional[str] = None
    device_id: str = Field(index=True) # Removed foreign key to device table
    runtime_kind: Optional[str] = Field(default=None, index=True)
    schedule: Optional[str] = None 
    schedule_policy: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    schedule_state: dict = Field(default_factory=dict, sa_column=Column(JSON))
    next_run_at: Optional[str] = Field(default=None, index=True)
    timeout: Optional[int] = None 
    order: Optional[int] = Field(default=0)
    created_at: float = Field(default_factory=time.time)


class TaskRuntime(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    task_id: str = Field(primary_key=True)
    device_id: str = Field(index=True)
    pid: Optional[int] = Field(default=None, index=True)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


class AppSetting(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    key: str = Field(primary_key=True)
    value: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: float = Field(default_factory=time.time)


class ServiceAccessToken(SQLModel, table=True):
    __tablename__ = "serviceaccesstoken"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    label: str = Field(default="未命名服务 Token", index=True)
    secret_hash: str = Field(index=True, unique=True)
    secret_encrypted: str = Field(default="", sa_column=Column(Text))
    masked_value: str = Field(default="")
    scopes: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    enabled: bool = Field(default=True, index=True)
    is_legacy: bool = Field(default=False, index=True)
    notes: str = Field(default="", sa_column=Column(Text))
    call_count: int = Field(default=0)
    last_used_at: Optional[float] = Field(default=None, index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class MobileSmsMessage(SQLModel, table=True):
    __tablename__ = "mobilesmsmessage"
    __table_args__ = (
        UniqueConstraint("device_id", "sms_id", name="uq_mobilesmsmessage_device_sms"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    device_id: str = Field(index=True)
    sms_id: str = Field(index=True)
    thread_id: str = Field(default="", index=True)
    address: str = Field(default="", index=True)
    person: str = Field(default="")
    body: str = Field(default="", sa_column=Column(Text))
    date_ms: int = Field(default=0, index=True)
    date_sent_ms: Optional[int] = Field(default=None, index=True)
    message_type: str = Field(default="inbox", index=True)
    read: Optional[bool] = Field(default=None, index=True)
    seen: Optional[bool] = Field(default=None, index=True)
    status: Optional[int] = Field(default=None, index=True)
    service_center: str = Field(default="")
    subscription_id: Optional[int] = Field(default=None, index=True)
    sim_slot_index: Optional[int] = Field(default=None, index=True)
    sim_display_name: str = Field(default="")
    sim_carrier_name: str = Field(default="")
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    source: str = Field(default="android", index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class WeChatMoment(SQLModel, table=True):
    """Durable CodeYun projection of a WeChat Moments timeline item."""

    __tablename__ = "wechatmoment"
    __table_args__ = (
        UniqueConstraint("account_key", "moment_id", name="uq_wechatmoment_account_moment"),
        Index("ix_wechatmoment_account_published", "account_key", "published_at"),
        {"extend_existing": True},
    )

    id: str = Field(primary_key=True)
    device_id: str = Field(default="", index=True)
    account_key: str = Field(index=True)
    moment_id: str = Field(index=True)
    source_tid: str = Field(default="")
    author_username: str = Field(default="", index=True)
    author_nickname: str = Field(default="", index=True)
    published_at: int = Field(default=0, index=True)
    content_available: bool = Field(default=False, index=True)
    content_type: int = Field(default=0, index=True)
    content_text: str = Field(default="", sa_column=Column(Text))
    title: str = Field(default="", sa_column=Column(Text))
    description: str = Field(default="", sa_column=Column(Text))
    content_url: str = Field(default="", sa_column=Column(Text))
    location_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    media_json: list = Field(default_factory=list, sa_column=Column(JSON))
    likes_json: list = Field(default_factory=list, sa_column=Column(JSON))
    comments_json: list = Field(default_factory=list, sa_column=Column(JSON))
    source_archive_path: str = Field(default="")
    source_content_hash: str = Field(default="", index=True)
    source_is_read: Optional[bool] = Field(default=None, index=True)
    source_last_read_at: Optional[int] = Field(default=None, index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time, index=True)


class FanxiuPseudoCodeCard(SQLModel, table=True):
    __tablename__ = "fanxiupseudocodecard"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    scope: str = Field(default="action", index=True)
    title: str = Field(default="", sa_column=Column(Text))
    body: str = Field(default="", sa_column=Column(Text))
    enabled: bool = Field(default=True, index=True)
    order_index: int = Field(default=0, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuStorageBagItemSetting(SQLModel, table=True):
    """User-managed settings for a stable storage-bag item type."""

    __tablename__ = "fanxiustoragebagitemsetting"
    __table_args__ = {"extend_existing": True}

    base_id: int = Field(primary_key=True)
    auto_claim: bool = Field(default=False, index=True)
    note: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    operation_template: str = Field(default="", index=True)
    yield_mode: str = Field(default="", index=True)
    analysis_status: str = Field(default="pending", index=True)
    analysis_fingerprint: str = Field(default="", index=True)
    analysis_reason: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    analyzed_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time, index=True)


class FanxiuStorageBagOpenEvent(SQLModel, table=True):
    """Immutable audit row for one verified storage-bag use/open action."""

    __tablename__ = "fanxiustoragebagopenevent"
    __table_args__ = (
        UniqueConstraint("action_key", name="uq_fanxiustoragebagopenevent_action_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    action_key: str = Field(index=True)
    base_id: int = Field(index=True)
    operation_template: str = Field(default="", index=True)
    opened_count: int = Field(default=0)
    rewards: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    runtime_before_fingerprint: str = Field(default="", index=True)
    runtime_after_fingerprint: str = Field(default="", index=True)
    evidence: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class FanxiuStorageBagYieldAggregate(SQLModel, table=True):
    """Materialized cumulative totals used to render per-open averages."""

    __tablename__ = "fanxiustoragebagyieldaggregate"
    __table_args__ = {"extend_existing": True}

    base_id: int = Field(primary_key=True)
    opened_count: int = Field(default=0)
    total_rewards: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    average_yield: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    updated_at: float = Field(default_factory=time.time, index=True)


class FanxiuPlayerProfileRecord(SQLModel, table=True):
    __tablename__ = "fanxiuplayerprofilerecord"
    __table_args__ = (
        UniqueConstraint("packet_id", name="uq_fanxiuplayerprofilerecord_packet_id"),
        Index(
            "ix_fanxiuplayerprofilerecord_role_date_battle",
            "role_id_text",
            "captured_date",
            "battle_score",
        ),
        Index(
            "ix_fanxiuplayerprofilerecord_role_xianlv_time_score",
            "role_id_text",
            "xianlv_team_observed_at",
            "xianlv_team_fight_score_max",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    packet_id: str = Field(index=True)
    protocol: str = Field(default="", index=True)
    source_kind: str = Field(default="", index=True)
    role_id: str = Field(default="", index=True)
    role_id_text: str = Field(default="", index=True)
    name: str = Field(default="", index=True)
    server: Optional[int] = Field(default=None, index=True)
    region_number: Optional[int] = Field(default=None, index=True)
    region_name: str = Field(default="", index=True)
    server_order: Optional[int] = Field(default=None, index=True)
    server_name: str = Field(default="", index=True)
    cultivation_level: Optional[int] = Field(default=None, index=True)
    cultivation_level_text: str = Field(default="", index=True)
    attack_value: Optional[float] = Field(default=None, index=True)
    attack_text: str = Field(default="")
    captured_at: str = Field(default="", index=True)
    captured_date: str = Field(default="", index=True)
    battle_score: Optional[float] = Field(default=None)
    battle_score_text: str = Field(default="")
    xianlv_team_fight_score_max: Optional[float] = Field(default=None)
    xianlv_team_fight_score_text: str = Field(default="")
    xianlv_team_observed_at: str = Field(default="")
    special_attributes: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    immortal_attributes: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    combat_attributes: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    attributes: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuChoiceKnowledge(SQLModel, table=True):
    """Shared Fanxiu knowledge for text answers and ordered choice options."""

    __tablename__ = "fanxiuchoiceknowledge"
    __table_args__ = (
        UniqueConstraint(
            "domain",
            "group_name",
            "normalized_prompt",
            name="uq_fanxiuchoiceknowledge_domain_group_prompt",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    domain: str = Field(index=True)
    group_name: str = Field(default="", index=True)
    prompt: str = Field(sa_column=Column(Text))
    normalized_prompt: str = Field(default="", index=True)
    interaction_mode: str = Field(default="choice_click", index=True)
    contexts: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    options: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    options_complete: bool = Field(default=False, index=True)
    order_index: int = Field(default=0, index=True)
    source: str = Field(default="manual", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

    @property
    def question(self) -> str:
        """Expose the legacy Lingquan prompt name during API migration."""

        return self.prompt

    @property
    def answer(self) -> str:
        """Return the first currently positive answer for legacy callers."""

        for option in self.options:
            if int(option.get("status") or 0) == 1:
                return str(option.get("text") or "")
        return ""


class FanxiuPacketBusinessRecord(SQLModel, table=True):
    __tablename__ = "fanxiupacketbusinessrecord"
    __table_args__ = (
        UniqueConstraint("domain", "record_key", name="uq_fanxiupacketbusinessrecord_domain_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    domain: str = Field(index=True)
    record_key: str = Field(index=True)
    protocol: str = Field(default="", index=True)
    packet_id: str = Field(default="", index=True)
    source_kind: str = Field(default="", index=True)
    entity_id: str = Field(default="", index=True)
    entity_name: str = Field(default="", index=True)
    captured_at: str = Field(default="", index=True)
    captured_date: str = Field(default="", index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuPacketDecodedRecord(SQLModel, table=True):
    __tablename__ = "fanxiupacketdecodedrecord"
    __table_args__ = (
        UniqueConstraint("packet_id", name="uq_fanxiupacketdecodedrecord_packet_id"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    packet_id: str = Field(index=True)
    record_id: str = Field(default="", index=True)
    pcap_name: str = Field(default="", index=True)
    capture_sha256: str = Field(default="", index=True)
    stream: int = Field(default=0, index=True)
    direction: str = Field(default="", index=True)
    frame_index: int = Field(default=0, index=True)
    offset: Optional[int] = Field(default=None, index=True)
    sn: Optional[int] = Field(default=None, index=True)
    pro_id: Optional[int] = Field(default=None, index=True)
    name: str = Field(default="", index=True)
    captured_at: str = Field(default="", index=True)
    captured_date: str = Field(default="", index=True)
    payload_len: Optional[int] = Field(default=None)
    decode_error: str = Field(default="", sa_column=Column(Text))
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuMailRecord(SQLModel, table=True):
    __tablename__ = "fanxiumailrecord"
    __table_args__ = (
        UniqueConstraint("mail_key", name="uq_fanxiumailrecord_mail_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    mail_key: str = Field(index=True)
    mail_id: str = Field(default="", index=True)
    title: str = Field(default="", index=True)
    normalized_title: str = Field(default="", index=True)
    mail_type: str = Field(default="", index=True)
    create_time_text: str = Field(default="", index=True)
    create_time_ms: Optional[int] = Field(default=None, index=True)
    source: str = Field(default="", index=True)
    status: str = Field(default="seen", index=True)
    execution_status: str = Field(default="", index=True)
    desired_status: str = Field(default="", index=True)
    present_in_runtime: bool = Field(default=False, index=True)
    reward_getted: Optional[bool] = Field(default=None, index=True)
    has_attachment: bool = Field(default=False, index=True)
    attachment_count: int = Field(default=0)
    runtime_index: Optional[int] = Field(default=None, index=True)
    runtime_sequence_fingerprint: str = Field(default="", index=True)
    last_runtime_sync_at: str = Field(default="", index=True)
    locked: bool = Field(default=False, index=True)
    action_policy: str = Field(default="", index=True)
    last_action_error: str = Field(default="", sa_column=Column(Text))
    seen_count: int = Field(default=0)
    first_seen_at: float = Field(default_factory=time.time)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_capture_at: str = Field(default="", index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuYunmengTrialActivity(SQLModel, table=True):
    """Persisted Yunmeng Trial event snapshot populated by an Agent collector."""

    __tablename__ = "fanxiuyunmengtrialactivity"
    __table_args__ = (
        UniqueConstraint(
            "cross_count",
            "start_date",
            "end_date",
            name="uq_fanxiuyunmengtrialactivity_scope_dates",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    cross_count: int = Field(default=0, index=True)
    start_date: str = Field(index=True)
    end_date: str = Field(index=True)
    game_rank_activity_id: Optional[int] = Field(default=None, index=True)
    game_shop_base_id: Optional[int] = Field(default=None, index=True)
    currency_type: Optional[int] = Field(default=None, index=True)
    current_currency: int = Field(default=0)
    cumulative_currency: int = Field(default=0)
    resource_strategy: dict = Field(default_factory=dict, sa_column=Column(JSON))
    captured_at: str = Field(default="", index=True)
    source_kind: str = Field(default="instrumentation", index=True)
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuYunmengTrialShopItem(SQLModel, table=True):
    __tablename__ = "fanxiuyunmengtrialshopitem"
    __table_args__ = (
        UniqueConstraint(
            "activity_id",
            "goods_id",
            name="uq_fanxiuyunmengtrialshopitem_activity_goods",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuyunmengtrialactivity.id", index=True)
    goods_id: int = Field(index=True)
    item_id: int = Field(index=True)
    source_order: int = Field(default=0, index=True)
    priority_order: Optional[int] = Field(default=None, index=True)
    locked: bool = Field(default=False, index=True)
    name: str = Field(default="", index=True)
    goods_num: int = Field(default=1)
    token_cost: int = Field(default=0)
    purchase_limit: int = Field(default=0)
    purchased_count: int = Field(default=0)
    discount: Optional[int] = Field(default=None)
    original_price: Optional[int] = Field(default=None)
    show_limit: str = Field(default="", sa_column=Column(Text))
    disappear_limit: str = Field(default="", sa_column=Column(Text))
    raw_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuYunmengTrialRanking(SQLModel, table=True):
    __tablename__ = "fanxiuyunmengtrialranking"
    __table_args__ = (
        UniqueConstraint(
            "activity_id",
            "ranking_scope",
            "rank",
            "role_key",
            name="uq_fanxiuyunmengtrialranking_activity_scope_rank_role",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuyunmengtrialactivity.id", index=True)
    ranking_scope: str = Field(default="personal", index=True)
    rank: int = Field(default=0, index=True)
    score: int = Field(default=0, index=True)
    role_key: str = Field(default="", index=True)
    name: str = Field(default="", index=True)
    server_id: Optional[int] = Field(default=None, index=True)
    club_name: str = Field(default="")
    is_self: bool = Field(default=False, index=True)
    raw_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuYunmengTrialMeasurement(SQLModel, table=True):
    """Immutable score/currency observation collected from the live Lua runtime."""

    __tablename__ = "fanxiuyunmengtrialmeasurement"
    __table_args__ = ({"extend_existing": True},)

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuyunmengtrialactivity.id", index=True)
    captured_at: str = Field(index=True)
    score: int = Field(default=0)
    exchange_currency: int = Field(default=0)
    rank: Optional[int] = Field(default=None)
    challenge_count_delta: Optional[int] = Field(default=None)
    note: str = Field(default="", sa_column=Column(Text))
    source_kind: str = Field(default="runtime_memory", index=True)
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class FanxiuExchangeActivity(SQLModel, table=True):
    """One persisted gameplay/resource ranking occurrence aggregate root."""

    __tablename__ = "fanxiuexchangeactivity"
    __table_args__ = (
        UniqueConstraint("instance_key", name="uq_fanxiuexchangeactivity_instance_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    instance_key: str = Field(index=True)
    family: str = Field(default="", index=True)
    activity_type: str = Field(index=True)
    runtime_id: str = Field(default="", index=True)
    game_activity_id: Optional[int] = Field(default=None, index=True)
    cross_count: int = Field(default=0, index=True)
    prepare_at: str = Field(default="", index=True)
    start_at: str = Field(default="", index=True)
    end_at: str = Field(default="", index=True)
    close_at: str = Field(default="", index=True)
    start_date: str = Field(index=True)
    end_date: str = Field(index=True)
    game_rank_activity_id: Optional[int] = Field(default=None, index=True)
    game_shop_base_id: Optional[int] = Field(default=None, index=True)
    currency_type: Optional[int] = Field(default=None, index=True)
    currency_name: str = Field(default="兑币")
    current_currency: int = Field(default=0)
    cumulative_currency: int = Field(default=0)
    resource_strategy: dict = Field(default_factory=dict, sa_column=Column(JSON))
    instance_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    captured_at: str = Field(default="", index=True)
    source_kind: str = Field(default="instrumentation", index=True)
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuExchangeActivityObservation(SQLModel, table=True):
    """Immutable occurrence snapshot for current/end/final activity analysis."""

    __tablename__ = "fanxiuexchangeactivityobservation"
    __table_args__ = (
        UniqueConstraint(
            "activity_id",
            "fingerprint",
            name="uq_fanxiuexchangeactivityobservation_activity_fingerprint",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuexchangeactivity.id", index=True)
    captured_at: str = Field(default="", index=True)
    lifecycle_phase: str = Field(default="active", index=True)
    snapshot_kind: str = Field(default="running", index=True)
    current_currency: int = Field(default=0)
    cumulative_currency: int = Field(default=0)
    shop_status: str = Field(default="", index=True)
    rankings_status: str = Field(default="", index=True)
    fingerprint: str = Field(index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class FanxiuExchangeShopItem(SQLModel, table=True):
    __tablename__ = "fanxiuexchangeshopitem"
    __table_args__ = (
        UniqueConstraint(
            "activity_id",
            "goods_id",
            name="uq_fanxiuexchangeshopitem_activity_goods",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuexchangeactivity.id", index=True)
    goods_id: int = Field(index=True)
    item_id: int = Field(index=True)
    source_order: int = Field(default=0, index=True)
    priority_order: Optional[int] = Field(default=None, index=True)
    locked: bool = Field(default=False, index=True)
    name: str = Field(default="", index=True)
    goods_num: int = Field(default=1)
    token_cost: int = Field(default=0)
    purchase_limit: int = Field(default=0)
    purchased_count: int = Field(default=0)
    discount: Optional[int] = Field(default=None)
    original_price: Optional[int] = Field(default=None)
    show_limit: str = Field(default="", sa_column=Column(Text))
    disappear_limit: str = Field(default="", sa_column=Column(Text))
    raw_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuExchangeRanking(SQLModel, table=True):
    __tablename__ = "fanxiuexchangeranking"
    __table_args__ = (
        UniqueConstraint(
            "activity_id", "ranking_scope", "rank", "role_key",
            name="uq_fanxiuexchangeranking_activity_scope_rank_role",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    activity_id: str = Field(foreign_key="fanxiuexchangeactivity.id", index=True)
    ranking_scope: str = Field(default="personal", index=True)
    rank: int = Field(default=0, index=True)
    score: int = Field(default=0, index=True)
    role_key: str = Field(default="", index=True)
    name: str = Field(default="", index=True)
    server_id: Optional[int] = Field(default=None, index=True)
    server_name: str = Field(default="")
    club_name: str = Field(default="")
    is_self: bool = Field(default=False, index=True)
    is_reward_guard: bool = Field(default=False, index=True)
    is_last_player: bool = Field(default=False, index=True)
    has_player: bool = Field(default=True, index=True)
    reward_rank_start: Optional[int] = Field(default=None)
    reward_rank_end: Optional[int] = Field(default=None)
    captured_at: str = Field(default="", index=True)
    raw_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuRankingLifecycleCheckpoint(SQLModel, table=True):
    """Durable result of one ranking occurrence lifecycle checkpoint."""

    __tablename__ = "fanxiurankinglifecyclecheckpoint"
    __table_args__ = (
        UniqueConstraint(
            "instance_key",
            "checkpoint_kind",
            "business_date",
            name="uq_fanxiurankingcheckpoint_instance_kind_date",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    task_id: str = Field(default="ranking-lifecycle", index=True)
    activity_type: str = Field(index=True)
    family: str = Field(index=True)
    instance_key: str = Field(index=True)
    runtime_id: str = Field(default="", index=True)
    activity_id: int = Field(default=0, index=True)
    checkpoint_kind: str = Field(index=True)
    business_date: str = Field(index=True)
    due_at: str = Field(index=True)
    status: str = Field(default="pending", index=True)
    attempt_count: int = Field(default=0)
    retry_at: str = Field(default="", index=True)
    completed_at: str = Field(default="", index=True)
    message: str = Field(default="", sa_column=Column(Text))
    result: dict = Field(default_factory=dict, sa_column=Column(JSON))
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FanxiuRankingCheckpointQuarantine(SQLModel, table=True):
    """Invalid test data, retained separately from real unfinished obligations."""

    checkpoint_id: str = Field(primary_key=True)
    original: dict = Field(sa_column=Column(JSON))
    provenance: dict = Field(sa_column=Column(JSON))
    archived_at: float = Field(default_factory=time.time)


class FeatureAccessPolicy(SQLModel, table=True):
    __tablename__ = "featureaccesspolicy"
    __table_args__ = {'extend_existing': True}

    subject_key: str = Field(primary_key=True)
    subject_type: str = Field(index=True)
    subject_user_id: Optional[int] = Field(default=None, index=True)
    overrides: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    updated_by_user_id: Optional[int] = Field(default=None, index=True)


class ResourceIdentity(SQLModel, table=True):
    __tablename__ = "resourceidentity"
    __table_args__ = (
        UniqueConstraint("resource_type", "legacy_pk", name="uq_resourceidentity_type_legacy"),
        {"extend_existing": True},
    )

    id: int = Field(primary_key=True)
    resource_type: str = Field(index=True)
    legacy_pk: str = Field(index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class ResourceAccessGrant(SQLModel, table=True):
    __tablename__ = "resourceaccessgrant"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_id", "subject_key", name="uq_resourceaccessgrant_resource_subject"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(index=True)
    resource_id: str = Field(index=True)
    subject_key: str = Field(index=True)
    subject_type: str = Field(index=True)
    subject_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    role: str = Field(default="viewer", index=True)
    # Explicit functions (view/download/edit/manage); NULL means the legacy role's mapping.
    capabilities: Optional[list[str]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class GithubProject(SQLModel, table=True):
    __tablename__ = "githubproject"
    __table_args__ = (
        UniqueConstraint("github_repo_id", name="uq_githubproject_repo_id"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    github_repo_id: int = Field(index=True)
    full_name: str = Field(index=True)
    html_url: str = Field(default="")
    default_branch: str = Field(default="")
    description: str = Field(default="", sa_column=Column(Text))
    homepage: str = Field(default="")
    language: str = Field(default="", index=True)
    license_spdx_id: str = Field(default="", index=True)
    topics: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    stars: int = Field(default=0, index=True)
    forks: int = Field(default=0, index=True)
    open_issues: int = Field(default=0, index=True)
    archived: bool = Field(default=False, index=True)
    disabled: bool = Field(default=False, index=True)
    private: bool = Field(default=False, index=True)
    created_at_github: str = Field(default="", index=True)
    pushed_at: str = Field(default="", index=True)
    updated_at_github: str = Field(default="", index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    last_checked_at: Optional[float] = Field(default=None, index=True)
    needs_review: bool = Field(default=True, index=True)
    analysis_note: str = Field(default="", sa_column=Column(Text))
    source_refs: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    update_notes: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class PokemonTcgCardRecord(SQLModel, table=True):
    __tablename__ = "pokemontcgcardrecord"
    __table_args__ = (
        UniqueConstraint("dataset_id", "source_card_slug", name="uq_pokemontcgcardrecord_dataset_slug"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    dataset_id: str = Field(index=True)
    source: str = Field(default="pkmncards", index=True)
    source_card_slug: str = Field(index=True)
    source_url: str = Field(default="", sa_column=Column(Text))
    set_slug: str = Field(default="", index=True)
    set_name: str = Field(default="", index=True)
    official_set_code: str = Field(default="", index=True)
    official_number: str = Field(default="", index=True)
    official_id: str = Field(default="", index=True)
    official_name: str = Field(default="", index=True)
    pokemon_species: str = Field(default="", index=True)
    display_title: str = Field(default="", sa_column=Column(Text))
    local_image_path: str = Field(default="", sa_column=Column(Text))
    image_sha256: str = Field(default="", index=True)
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    zh_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    translation_version: str = Field(default="", index=True)
    fetched_at: str = Field(default="", index=True)
    translated_at: str = Field(default="", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class ZaohuaAlchemyRecipe(SQLModel, table=True):
    __tablename__ = "zaohuaalchemyrecipe"
    __table_args__ = {"extend_existing": True}

    recipe_id: int = Field(primary_key=True)
    source_build_id: str = Field(default="", index=True)
    name: str = Field(default="", index=True)
    technique: str = Field(default="", sa_column=Column(Text))
    output_item_id: int = Field(default=0, index=True)
    output_item_name: str = Field(default="", index=True)
    output_count: int = Field(default=0)
    output_grade_id: int = Field(default=0, index=True)
    output_grade_name: str = Field(default="", index=True)
    output_icon_path: str = Field(default="", sa_column=Column(Text))
    output_price: float = Field(default=0)
    output_description: str = Field(default="", sa_column=Column(Text))
    output_effect_description: str = Field(default="", sa_column=Column(Text))
    output_use_effect: str = Field(default="", sa_column=Column(Text))
    output_augment: int = Field(default=0)
    output_efficacy: int = Field(default=0)
    output_add_drug_tolerance: int = Field(default=0)
    output_drug_max: int = Field(default=0)
    attr_limits: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    example_items: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    state_rules: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    search_text: str = Field(default="", sa_column=Column(Text))
    source_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    content_hash: str = Field(default="", index=True)
    is_active: bool = Field(default=True, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class ZaohuaHerb(SQLModel, table=True):
    __tablename__ = "zaohuaherb"
    __table_args__ = {"extend_existing": True}

    item_id: int = Field(primary_key=True)
    source_build_id: str = Field(default="", index=True)
    display_order: int = Field(default=0, index=True)
    name: str = Field(default="", index=True)
    description: str = Field(default="", sa_column=Column(Text))
    effect_description: str = Field(default="", sa_column=Column(Text))
    icon_path: str = Field(default="", sa_column=Column(Text))
    grade_id: int = Field(default=0, index=True)
    grade_name: str = Field(default="", index=True)
    element_id: int = Field(default=0, index=True)
    element_key: str = Field(default="", index=True)
    element_name: str = Field(default="", index=True)
    price: float = Field(default=0)
    lingqi: int = Field(default=0)
    crafting_attributes: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    recipe_count: int = Field(default=0, index=True)
    recipes: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    search_text: str = Field(default="", sa_column=Column(Text))
    source_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    content_hash: str = Field(default="", index=True)
    is_active: bool = Field(default=True, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfDocument(SQLModel, table=True):
    __tablename__ = "pdfdocument"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "source_device_id", "source_absolute_path", name="uq_pdfdocument_owner_source"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    title: str = Field(default="")
    source_device_file_id: Optional[int] = Field(default=None, foreign_key="devicefile.id", index=True)
    source_entry_id: str = Field(default="", index=True)
    source_device_id: str = Field(default="", index=True)
    source_absolute_path: str = Field(default="", index=True)
    mime_type: str = Field(default="application/pdf", index=True)
    size_bytes: Optional[int] = Field(default=None, index=True)
    content_hash: Optional[str] = Field(default=None, index=True)
    hash_algorithm: str = Field(default="sha256")
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfUserState(SQLModel, table=True):
    __tablename__ = "pdfuserstate"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", name="uq_pdfuserstate_document_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    current_page: int = Field(default=1)
    zoom: str = Field(default="auto")
    sidebar_open: bool = Field(default=True)
    state_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryReadingState(SQLModel, table=True):
    __tablename__ = "libraryreadingstate"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_id", "user_id", name="uq_libraryreadingstate_resource_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    user_id: int = Field(foreign_key="user.id", index=True)
    chapter_id: str = Field(default="", max_length=512)
    character_offset: int = Field(default=0)
    chapter_revision: str = Field(default="", max_length=128)
    state_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryQaConversation(SQLModel, table=True):
    """Personal reading conversation per book; revisions prevent cross-window overwrite."""
    __tablename__ = "libraryqaconversation"
    id: str = Field(primary_key=True, max_length=64)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(max_length=40)
    resource_id: str = Field(index=True, max_length=300)
    turns: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    revision: int = Field(default=0)
    updated_at: float = Field(default_factory=time.time)


class LibraryReadingNote(SQLModel, table=True):
    """One personal notebook page per book/catalog scope; empty chapter means book."""
    __tablename__ = "libraryreadingnote"
    id: str = Field(primary_key=True, max_length=64)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    chapter_id: str = Field(default="", max_length=512)
    content: str = Field(default="", sa_column=Column(Text))
    revision: int = Field(default=0)
    updated_at: float = Field(default_factory=time.time)


class LibraryAnnotation(SQLModel, table=True):
    __tablename__ = "libraryannotation"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "resource_type",
            "resource_id",
            "chapter_id",
            "id",
            name="uq_libraryannotation_user_resource_id",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    chapter_id: str = Field(default="", index=True, max_length=512)
    kind: str = Field(default="highlight", index=True, max_length=24)
    color: str = Field(default="yellow", max_length=32)
    quote_text: str = Field(default="", sa_column=Column(Text))
    prefix_text: str = Field(default="", sa_column=Column(Text))
    suffix_text: str = Field(default="", sa_column=Column(Text))
    start_offset: int = Field(default=0)
    end_offset: int = Field(default=0)
    source_revision: str = Field(default="", max_length=128)
    comment_text: str = Field(default="", sa_column=Column(Text))
    position_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryBookAsset(SQLModel, table=True):
    __tablename__ = "librarybookasset"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "source_kind", name="uq_librarybookasset_owner_source"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    source_kind: str = Field(index=True, max_length=80)
    title: str = Field(default="", max_length=240)
    author: str = Field(default="", max_length=160)
    cover_color: str = Field(default="#315f53", max_length=32)
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryBookPlacement(SQLModel, table=True):
    __tablename__ = "librarybookplacement"
    __table_args__ = (
        UniqueConstraint("book_asset_id", "user_id", name="uq_librarybookplacement_asset_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    book_asset_id: str = Field(foreign_key="librarybookasset.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: Optional[str] = Field(default=None, index=True)
    folder_id: Optional[str] = Field(default=None, index=True)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    article_reading_mode: Optional[str] = Field(default=None, max_length=16)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfLibraryBookshelf(SQLModel, table=True):
    __tablename__ = "pdflibrarybookshelf"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_pdflibrarybookshelf_user_name"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str = Field(default="", max_length=80)
    sort_index: int = Field(default=0, index=True)
    logical_page_target_characters: int = Field(default=1600)
    article_reading_mode: str = Field(default="scroll", max_length=16)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfBookshelfViewSetting(SQLModel, table=True):
    __tablename__ = "pdfbookshelfviewsetting"
    __table_args__ = (
        UniqueConstraint("bookshelf_id", "user_id", name="uq_pdfbookshelfviewsetting_bookshelf_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    bookshelf_id: str = Field(foreign_key="pdflibrarybookshelf.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    thickness_scale: float = Field(default=1.0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfBookshelfPlacement(SQLModel, table=True):
    __tablename__ = "pdfbookshelfplacement"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", name="uq_pdfbookshelfplacement_document_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: Optional[str] = Field(default=None, index=True)
    folder_id: Optional[str] = Field(default=None, index=True)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryFolder(SQLModel, table=True):
    __tablename__ = "libraryfolder"
    __table_args__ = (
        UniqueConstraint("bookshelf_id", "owner_user_id", "name", name="uq_libraryfolder_shelf_owner_name"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: str = Field(foreign_key="pdflibrarybookshelf.id", index=True)
    name: str = Field(default="资料夹", max_length=80)
    color_override: Optional[str] = Field(default=None, max_length=32)
    min_thickness_mm: Optional[float] = Field(default=None)
    fixed_thickness_mm: Optional[float] = Field(default=None)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfPageNote(SQLModel, table=True):
    __tablename__ = "pdfpagenote"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", "page_number", name="uq_pdfpagenote_document_user_page"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    page_number: int = Field(index=True)
    content_html: str = Field(default="", sa_column=Column(Text))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class DocumentAsset(SQLModel, table=True):
    __tablename__ = "documentasset"
    __table_args__ = {'extend_existing': True}

    id: Optional[int] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    title: str = Field(default="")
    original_filename: str = Field(index=True)
    media_type: str = Field(default="text/plain", index=True)
    file_ext: str = Field(default="", index=True)
    size_bytes: int = Field(default=0)
    sha256: str = Field(index=True)
    source_char_count: int = Field(default=0)
    status: str = Field(default="uploaded", index=True)
    latest_run_id: Optional[str] = Field(default=None, index=True)
    latest_summary: str = Field(default="")
    latest_query_at: Optional[float] = Field(default=None, index=True)
    run_count: int = Field(default=0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class DocumentReductionRun(SQLModel, table=True):
    __tablename__ = "documentreductionrun"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    provider: str = Field(default="", index=True)
    model: str = Field(default="", index=True)
    task_type: str = Field(default="document_index", index=True)
    status: str = Field(default="pending", index=True)
    branch_factor: int = Field(default=8)
    source_unit_count: int = Field(default=0)
    source_unit_truncated_count: int = Field(default=0)
    estimated_level_count: int = Field(default=0)
    current_level_index: int = Field(default=0)
    current_level_chunk_count: int = Field(default=0)
    current_level_completed_chunk_count: int = Field(default=0)
    completed_chunk_count: int = Field(default=0)
    level_count: int = Field(default=0)
    node_count: int = Field(default=0)
    top_summary: str = Field(default="")
    error_message: Optional[str] = Field(default=None)
    created_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class DocumentQueryHistory(SQLModel, table=True):
    __tablename__ = "documentqueryhistory"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    document_id: str = Field(index=True)
    run_id: Optional[str] = Field(default=None, index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    provider: str = Field(default="", index=True)
    model: str = Field(default="", index=True)
    query_text: str = Field(default="")
    answer_text: str = Field(default="")
    status: str = Field(default="completed", index=True)
    matched_node_count: int = Field(default=0)
    matched_source_count: int = Field(default=0)
    error_message: Optional[str] = Field(default=None)
    created_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class GitReductionRun(SQLModel, table=True):
    __tablename__ = "gitreductionrun"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    entry_id: str = Field(index=True)
    cwd: str = Field(default="", index=True)
    provider: str = Field(default="", index=True)
    model: str = Field(default="", index=True)
    style: str = Field(default="summary")
    include_body: bool = Field(default=True)
    branch_factor: int = Field(default=10)
    auto_commit: bool = Field(default=False, index=True)
    add_all: bool = Field(default=True)
    status: str = Field(default="pending", index=True)
    repo_root: str = Field(default="")
    branch: str = Field(default="")
    source_unit_count: int = Field(default=0)
    source_unit_truncated_count: int = Field(default=0)
    estimated_level_count: int = Field(default=0)
    current_level_index: int = Field(default=0)
    current_level_chunk_count: int = Field(default=0)
    current_level_completed_chunk_count: int = Field(default=0)
    completed_chunk_count: int = Field(default=0)
    level_count: int = Field(default=0)
    node_count: int = Field(default=0)
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    commit_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class AutoGitCommitRun(SQLModel, table=True):
    __tablename__ = "autogitcommitrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    status: str = Field(default="pending", index=True)
    trigger_reason: str = Field(default="scheduled", index=True)
    run_date: str = Field(default="", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    repo_count: int = Field(default=0)
    changed_repo_count: int = Field(default=0)
    committed_repo_count: int = Field(default=0)
    skipped_repo_count: int = Field(default=0)
    failed_repo_count: int = Field(default=0)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    queue_task_id: Optional[str] = Field(default=None, index=True)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexDailySummaryRun(SQLModel, table=True):
    __tablename__ = "codexdailysummaryrun"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    scope_key: str = Field(default="", index=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    root_key: str = Field(default="", index=True)
    root_dir: str = Field(default="", index=True)
    summary_date: str = Field(default="", index=True)
    timezone: str = Field(default="Asia/Shanghai")
    provider: str = Field(default="", index=True)
    generated_by: str = Field(default="deepseek", index=True)
    model: str = Field(default="", index=True)
    prompt_version: str = Field(default="", index=True)
    force_requested: bool = Field(default=False, index=True)
    status: str = Field(default="pending", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    thread_count: int = Field(default=0)
    turn_count: int = Field(default=0)
    user_message_count: int = Field(default=0)
    assistant_message_count: int = Field(default=0)
    summary_text: str = Field(default="")
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexDiaryImportRun(SQLModel, table=True):
    __tablename__ = "codexdiaryimportrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    diary_date: str = Field(default="", index=True)
    timezone: str = Field(default="Asia/Shanghai")
    scope_key: str = Field(default="", index=True)
    entry_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    entry_snapshot: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    confirm_duplicate: bool = Field(default=False, index=True)
    replace_existing: bool = Field(default=False, index=True)
    status: str = Field(default="pending", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    source_thread_count: int = Field(default=0)
    source_turn_count: int = Field(default=0)
    source_user_message_count: int = Field(default=0)
    source_assistant_message_count: int = Field(default=0)
    created_note_count: int = Field(default=0)
    created_note_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    duplicate_note_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class NoteMetadataFeedback(SQLModel, table=True):
    __tablename__ = "notemetadatafeedback"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    note_id: str = Field(index=True)
    status: str = Field(default="pending", index=True)
    source_kind: str = Field(default="manual_update", index=True)
    source_kinds: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    source_ref_id: Optional[str] = Field(default=None, index=True)
    field_signature: str = Field(default="", index=True)
    field_names: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    before_snapshot: Optional[dict[str, Any]] = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    after_snapshot: Optional[dict[str, Any]] = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    title_sample: str = Field(default="")
    content_summary: str = Field(default="")
    content_hash: str = Field(default="", index=True)
    content_length: int = Field(default=0)
    event_count: int = Field(default=1)
    consumer_run_id: Optional[str] = Field(default=None, index=True)
    first_event_at: float = Field(default_factory=time.time, index=True)
    last_event_at: float = Field(default_factory=time.time, index=True)
    consumed_at: Optional[float] = Field(default=None, index=True)
    compressed_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class NoteMetadataFeedbackOptimizationRun(SQLModel, table=True):
    __tablename__ = "notemetadatafeedbackoptimizationrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    status: str = Field(default="pending", index=True)
    trigger_reason: str = Field(default="manual", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    provider: str = Field(default="codex_cli", index=True)
    model: str = Field(default="", index=True)
    sample_count: int = Field(default=0)
    consumed_feedback_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    changed_files: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    backup_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    result_text: str = Field(default="")
    test_results: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    queue_task_id: Optional[str] = Field(default=None, index=True)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexMaintenanceFeedback(SQLModel, table=True):
    __tablename__ = "codexmaintenancefeedback"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    status: str = Field(default="pending", index=True)
    source_kind: str = Field(default="", index=True)
    source_ref_id: str = Field(default="", index=True)
    source_date: str = Field(default="", index=True)
    stage: str = Field(default="", index=True)
    error_type: str = Field(default="", index=True)
    error_message: str = Field(default="")
    context_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    event_count: int = Field(default=1)
    consumer_run_id: Optional[str] = Field(default=None, index=True)
    first_event_at: float = Field(default_factory=time.time, index=True)
    last_event_at: float = Field(default_factory=time.time, index=True)
    consumed_at: Optional[float] = Field(default=None, index=True)
    compressed_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class AttendanceServiceConfig(SQLModel, table=True):
    __tablename__ = "attendanceserviceconfig"
    __table_args__ = {"extend_existing": True}

    id: int = Field(default=1, primary_key=True)
    current_wjx_account_id: Optional[str] = Field(default=None, index=True)
    execution_device_entry_id: Optional[str] = Field(default=None, index=True)
    granted_user_ids: List[int] = Field(default_factory=list, sa_column=Column(JSON))
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheRoot(SQLModel, table=True):
    __tablename__ = "codextextcacheroot"
    __table_args__ = {"extend_existing": True}

    root_key: str = Field(primary_key=True)
    root_dir: str = Field(index=True)
    default_root_dir: str = Field(default="")
    state_db_path: str = Field(default="")
    session_index_path: str = Field(default="")
    global_state_path: str = Field(default="")
    workspace_roots: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    state_db_mtime_ns: Optional[int] = Field(default=None)
    state_db_size: Optional[int] = Field(default=None)
    session_index_mtime_ns: Optional[int] = Field(default=None)
    session_index_size: Optional[int] = Field(default=None)
    global_state_mtime_ns: Optional[int] = Field(default=None)
    global_state_size: Optional[int] = Field(default=None)
    refreshed_at: float = Field(default_factory=time.time)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheThread(SQLModel, table=True):
    __tablename__ = "codextextcachethread"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", name="uq_codextextcachethread_root_thread"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    title: str = Field(default="")
    preview: Optional[str] = Field(default=None)
    cwd: Optional[str] = Field(default=None, index=True)
    original_cwd: Optional[str] = Field(default=None)
    rollout_path: Optional[str] = Field(default=None)
    created_at_source: Optional[float] = Field(default=None, index=True)
    updated_at_source: Optional[float] = Field(default=None, index=True)
    archived: bool = Field(default=False, index=True)
    project_label: str = Field(default="", index=True)
    project_secondary_label: Optional[str] = Field(default=None)
    workspace_root: Optional[str] = Field(default=None)
    rollout_mtime_ns: Optional[int] = Field(default=None)
    rollout_size: Optional[int] = Field(default=None)
    message_count: int = Field(default=0)
    user_message_count: int = Field(default=0)
    assistant_message_count: int = Field(default=0)
    refreshed_at: float = Field(default_factory=time.time)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheMessage(SQLModel, table=True):
    __tablename__ = "codextextcachemessage"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", "seq", name="uq_codextextcachemessage_root_thread_seq"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    seq: int = Field(index=True)
    timestamp: Optional[str] = Field(default=None)
    role: str = Field(default="", index=True)
    phase: Optional[str] = Field(default=None, index=True)
    text: str = Field(default="")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheTurn(SQLModel, table=True):
    __tablename__ = "codextextcacheturn"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", "turn_index", name="uq_codextextcacheturn_root_thread_turn"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    turn_index: int = Field(index=True)
    user_seq: int = Field(default=0)
    assistant_seq: Optional[int] = Field(default=None)
    start_at: float = Field(default=0, index=True)
    end_at: float = Field(default=0, index=True)
    duration_seconds: float = Field(default=0)
    completed: bool = Field(default=False, index=True)
    preview: Optional[str] = Field(default=None)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class AttendanceAccountAsset(SQLModel, table=True):
    __tablename__ = "attendanceaccountasset"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    provider: str = Field(default="wjx", index=True)
    name: str = Field(index=True)
    login_username: str
    password_encrypted: str = Field(default="")
    is_active: bool = Field(default=True, index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class AttendanceOrderRefundHistory(SQLModel, table=True):
    __tablename__ = "attendanceorderrefundhistory"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    requested_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    operator_username: str = Field(default="", index=True)
    operator_nickname: str = Field(default="", index=True)
    execution_device_entry_id: Optional[str] = Field(default=None, index=True)
    student_name: str = Field(default="", index=True)
    wechat_order_id: str = Field(default="", index=True)
    merchant_order_id: str = Field(default="", index=True)
    order_amount: str = Field(default="")
    refunded_amount: str = Field(default="")
    remaining_amount: str = Field(default="")
    refund_amount: str = Field(default="")
    refund_reason: str = Field(default="")
    result_text: str = Field(default="")
    raw_row_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class SheetDocument(SQLModel, table=True):
    __tablename__ = "sheetdocument"
    __table_args__ = (
        UniqueConstraint("scope", "owner_type", "owner_key", "sheet_key", name="uq_sheetdocument_owner_locator"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=generate_sheet_document_id, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    scope: str = Field(default="", index=True)
    owner_type: str = Field(default="", index=True)
    owner_key: str = Field(default="", index=True)
    sheet_key: str = Field(default="", index=True)
    title: str = Field(default="")
    engine: str = Field(default="handsontable", index=True)
    document_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    version: int = Field(default=1)
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class SheetPageSnapshot(SQLModel, table=True):
    __tablename__ = "sheetpagesnapshot"
    __table_args__ = (
        UniqueConstraint(
            "sheet_id",
            "sheet_version",
            "sheet_updated_at",
            "workbook_id",
            "page",
            "page_size_key",
            "paginate_key",
            "include_workbook_context",
            name="uq_sheetpagesnapshot_lookup",
        ),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    sheet_id: str = Field(index=True)
    sheet_numeric_id: Optional[int] = Field(default=None, index=True)
    sheet_version: int = Field(index=True)
    sheet_updated_at: float = Field(index=True)
    workbook_id: int = Field(default=0, index=True)
    page: int = Field(default=1, index=True)
    page_size_key: int = Field(default=0, index=True)
    paginate_key: str = Field(default="", index=True)
    include_workbook_context: bool = Field(default=True, index=True)
    document_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    pagination_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    workbook_items_json: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    parent_workbook_id: Optional[int] = Field(default=None, index=True)
    defined_names_context_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)


class AttendanceDataImport(SQLModel, table=True):
    """One immutable source-file ingestion attempt for attendance master data."""

    __tablename__ = "attendance_data_import"
    __table_args__ = (
        UniqueConstraint(
            "dataset_type",
            "scope_key",
            "content_sha256",
            name="uq_attendance_data_import_source",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    dataset_type: str = Field(index=True)
    scope_key: str = Field(index=True)
    source_filename: str = Field(default="")
    content_sha256: str = Field(index=True)
    byte_size: int = Field(default=0)
    raw_file_path: str = Field(default="")
    collector_device: str = Field(default="", index=True)
    collected_at: float = Field(default=0)
    received_at: float = Field(default_factory=time.time, index=True)
    completed_at: float = Field(default=0)
    status: str = Field(default="processing", index=True)
    total_rows: int = Field(default=0)
    inserted_rows: int = Field(default=0)
    updated_rows: int = Field(default=0)
    unchanged_rows: int = Field(default=0)
    skipped_rows: int = Field(default=0)
    conflict_rows: int = Field(default=0)
    error_summary: str = Field(default="")


class AttendanceUser(SQLModel, table=True):
    """Current Xiaoetong user master, unique within one shop."""

    __tablename__ = "attendance_user"
    __table_args__ = (
        UniqueConstraint("shop_id", "xiaoe_user_id", name="uq_attendance_user_shop_source"),
        Index("ix_attendance_user_shop_bind_phone", "shop_id", "bind_phone"),
        Index("ix_attendance_user_shop_collect_phone", "shop_id", "collect_phone"),
        Index("ix_attendance_user_shop_receive_phone", "shop_id", "last_receive_phone"),
        Index("ix_attendance_user_shop_real_name", "shop_id", "real_name"),
        Index("ix_attendance_user_shop_nickname", "shop_id", "nickname"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    shop_id: int = Field(index=True)
    xiaoe_user_id: str = Field(index=True)
    nickname: str = Field(default="")
    real_name: str = Field(default="")
    from_channel: str = Field(default="")
    bind_phone: str = Field(default="")
    collect_phone: str = Field(default="")
    last_receive_phone: str = Field(default="")
    account_status: str = Field(default="")
    remark_name: str = Field(default="")
    registered_at: str = Field(default="")
    row_hash: str = Field(default="", index=True)
    source_payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    first_seen_at: float = Field(default_factory=time.time)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    last_import_id: str = Field(default="", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LocalJobRun(SQLModel, table=True):
    """Durable execution record for a whitelisted local one-shot job."""

    __tablename__ = "localjobrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, index=True)
    job_type: str = Field(index=True)
    resource_key: str = Field(default="", index=True)
    status: str = Field(default="queued", index=True)
    stage: str = Field(default="queued", index=True)
    message: str = Field(default="等待本地 Worker 执行")
    input_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    worker_pid: Optional[int] = Field(default=None, index=True)
    worker_started_at: Optional[float] = Field(default=None)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    cancel_requested_at: Optional[float] = Field(default=None, index=True)
    stdout_path: str = Field(default="")
    stderr_path: str = Field(default="")
    attempt_count: int = Field(default=0)
    queued_at: float = Field(default_factory=time.time, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)


class AttendancePaymentLedger(SQLModel, table=True):
    """Immutable-ish WeChat Pay ledger event imported from source CSV."""

    __tablename__ = "attendance_payment_ledger"
    __table_args__ = (
        UniqueConstraint("merchant_id", "voucher_id", name="uq_attendance_payment_ledger_voucher"),
        Index("ix_attendance_payment_ledger_merchant_flow", "merchant_id", "flow_order"),
        Index("ix_attendance_payment_ledger_merchant_event", "merchant_id", "event_time"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    merchant_id: str = Field(index=True)
    event_time: str = Field(default="", index=True)
    business_order: str = Field(default="", index=True)
    flow_order: str = Field(default="", index=True)
    money_cents: int = Field(default=0)
    balance_cents: int = Field(default=0)
    submitter: str = Field(default="")
    fee_cents: int = Field(default=0)
    voucher_id: str = Field(index=True)
    row_hash: str = Field(default="", index=True)
    source_payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    last_import_id: str = Field(default="", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class AttendancePaymentOrder(SQLModel, table=True):
    """Fast local order projection derived exclusively from payment ledger rows."""

    __tablename__ = "attendance_payment_order"
    __table_args__ = (
        UniqueConstraint("merchant_id", "flow_order", name="uq_attendance_payment_order_flow"),
        Index("ix_attendance_payment_order_merchant_voucher", "merchant_id", "merchant_order_id"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    merchant_id: str = Field(index=True)
    flow_order: str = Field(index=True)
    merchant_order_id: str = Field(default="", index=True)
    paid_at: str = Field(default="", index=True)
    paid_amount_cents: int = Field(default=0)
    refunded_amount_cents: int = Field(default=0)
    net_amount_cents: int = Field(default=0)
    last_event_at: str = Field(default="")
    updated_at: float = Field(default_factory=time.time)


class WorkbookDocument(SQLModel, table=True):
    __tablename__ = "workbookdocument"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=generate_sheet_document_id, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    title: str = Field(default="")
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class WorkbookSheetLink(SQLModel, table=True):
    __tablename__ = "workbooksheetlink"
    __table_args__ = (
        UniqueConstraint("workbook_id", "sheet_id", name="uq_workbooksheetlink_workbook_sheet"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    workbook_id: str = Field(index=True)
    sheet_id: str = Field(index=True)
    order_index: int = Field(default=0, index=True)
    created_at: float = Field(default_factory=time.time)


class AttendanceWjxDataSyncState(SQLModel, table=True):
    __tablename__ = "attendancewjxdatasyncstate"
    __table_args__ = {"extend_existing": True}

    activity_id: str = Field(primary_key=True)
    template_id: str = Field(default="wjx-course-catalog", index=True)
    last_max_seq: int = Field(default=0)
    last_incremental_count: int = Field(default=0)
    stored_count: int = Field(default=0)
    last_used_all_pages: bool = Field(default=False)
    last_sync_at: Optional[float] = Field(default=None, index=True)
    last_success_at: Optional[float] = Field(default=None, index=True)
    last_error: Optional[str] = Field(default=None)
    execution_device_entry_id: Optional[str] = Field(default=None, index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class AttendanceWjxDataEntry(SQLModel, table=True):
    __tablename__ = "attendancewjxdataentry"
    __table_args__ = (
        UniqueConstraint("activity_id", "seq", name="uq_attendancewjxdataentry_activity_seq"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    activity_id: str = Field(index=True)
    seq: int = Field(index=True)
    submitted_at_text: str = Field(default="", index=True)
    duration_text: str = Field(default="")
    source: str = Field(default="", index=True)
    source_detail: str = Field(default="")
    source_ip: str = Field(default="", index=True)
    course_name: str = Field(default="", index=True)
    student_id_text: str = Field(default="", index=True)
    student_name: str = Field(default="", index=True)
    correction_request: str = Field(default="")
    extra_note: str = Field(default="")
    process_status: str = Field(default="", index=True)
    process_note: str = Field(default="")
    match_result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    revision_result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    raw_row_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    synced_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class EastmoneyTradeSyncRun(SQLModel, table=True):
    __tablename__ = "eastmoneytradesyncrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    account_label: str = Field(default="", index=True)
    start_date: str = Field(default="", index=True)
    end_date: str = Field(default="", index=True)
    status: str = Field(default="running", index=True)
    captured_at: Optional[float] = Field(default=None, index=True)
    inserted_count: int = Field(default=0)
    updated_count: int = Field(default=0)
    trade_record_count: int = Field(default=0)
    position_count: int = Field(default=0)
    asset_summary_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    started_at: float = Field(default_factory=time.time, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class EastmoneyTradeRecord(SQLModel, table=True):
    __tablename__ = "eastmoneytraderecord"
    __table_args__ = (
        UniqueConstraint("user_id", "source_key", name="uq_eastmoneytraderecord_user_source_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    sync_run_id: str = Field(default="", foreign_key="eastmoneytradesyncrun.id", index=True)
    account_label: str = Field(default="", index=True)
    source: str = Field(default="", index=True)
    source_key: str = Field(index=True)
    market: str = Field(default="", index=True)
    trade_date: str = Field(default="", index=True)
    trade_time: str = Field(default="", index=True)
    security_code: str = Field(default="", index=True)
    security_name: str = Field(default="", index=True)
    direction: str = Field(default="", index=True)
    quantity: str = Field(default="")
    price: str = Field(default="")
    occurrence_date: str = Field(default="", index=True)
    occurrence_time: str = Field(default="", index=True)
    occurrence_amount: str = Field(default="")
    amount: str = Field(default="")
    fee: str = Field(default="")
    commission: str = Field(default="")
    stamp_tax: str = Field(default="")
    transfer_fee: str = Field(default="")
    other_fee: str = Field(default="")
    currency: str = Field(default="", index=True)
    deal_id: str = Field(default="", index=True)
    shareholder_account: str = Field(default="", index=True)
    share_balance: str = Field(default="")
    fund_balance: str = Field(default="")
    extended_name: str = Field(default="", index=True)
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    raw_text: str = Field(default="", sa_column=Column(Text))
    quantity_value: Optional[float] = Field(default=None, index=True)
    price_value: Optional[float] = Field(default=None, index=True)
    occurrence_amount_value: Optional[float] = Field(default=None, index=True)
    amount_value: Optional[float] = Field(default=None, index=True)
    fee_value: Optional[float] = Field(default=None, index=True)
    commission_value: Optional[float] = Field(default=None, index=True)
    stamp_tax_value: Optional[float] = Field(default=None, index=True)
    transfer_fee_value: Optional[float] = Field(default=None, index=True)
    other_fee_value: Optional[float] = Field(default=None, index=True)
    share_balance_value: Optional[float] = Field(default=None, index=True)
    fund_balance_value: Optional[float] = Field(default=None, index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class EastmoneyAssetSnapshot(SQLModel, table=True):
    __tablename__ = "eastmoneyassetsnapshot"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    sync_run_id: str = Field(foreign_key="eastmoneytradesyncrun.id", index=True)
    account_label: str = Field(default="", index=True)
    captured_at: float = Field(default_factory=time.time, index=True)
    total_asset: str = Field(default="")
    market_value: str = Field(default="")
    cash_available: str = Field(default="")
    cash_balance: str = Field(default="")
    withdrawable: str = Field(default="")
    frozen: str = Field(default="")
    pnl: str = Field(default="")
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class EastmoneyPositionSnapshot(SQLModel, table=True):
    __tablename__ = "eastmoneypositionsnapshot"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    sync_run_id: str = Field(foreign_key="eastmoneytradesyncrun.id", index=True)
    account_label: str = Field(default="", index=True)
    source: str = Field(default="", index=True)
    market: str = Field(default="", index=True)
    captured_at: float = Field(default_factory=time.time, index=True)
    security_code: str = Field(default="", index=True)
    security_name: str = Field(default="", index=True)
    quantity: str = Field(default="")
    available_quantity: str = Field(default="")
    cost_price: str = Field(default="")
    current_price: str = Field(default="")
    market_value: str = Field(default="")
    pnl: str = Field(default="")
    pnl_ratio: str = Field(default="")
    currency: str = Field(default="", index=True)
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)


class EastmoneyStatementImport(SQLModel, table=True):
    __tablename__ = "eastmoneystatementimport"
    __table_args__ = (
        UniqueConstraint("user_id", "file_sha256", name="uq_eastmoneystatementimport_user_file_sha256"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    sync_run_id: str = Field(default="", foreign_key="eastmoneytradesyncrun.id", index=True)
    account_label: str = Field(default="", index=True)
    source: str = Field(default="pdf_statement", index=True)
    file_name: str = Field(default="", index=True)
    file_path: str = Field(default="")
    file_size: int = Field(default=0)
    file_mtime: float = Field(default=0.0, index=True)
    file_sha256: str = Field(index=True)
    print_time: str = Field(default="", index=True)
    printed_at: Optional[float] = Field(default=None, index=True)
    query_start_date: str = Field(default="", index=True)
    query_end_date: str = Field(default="", index=True)
    customer_name: str = Field(default="", index=True)
    customer_no: str = Field(default="", index=True)
    fund_account: str = Field(default="", index=True)
    sh_account: str = Field(default="", index=True)
    sz_account: str = Field(default="", index=True)
    asset_summary_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    position_count: int = Field(default=0)
    flow_count: int = Field(default=0)
    trade_record_count: int = Field(default=0)
    raw_text: str = Field(default="", sa_column=Column(Text))
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    imported_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class EastmoneyFundFlowRecord(SQLModel, table=True):
    __tablename__ = "eastmoneyfundflowrecord"
    __table_args__ = (
        UniqueConstraint("user_id", "source_key", name="uq_eastmoneyfundflowrecord_user_source_key"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    statement_import_id: str = Field(default="", foreign_key="eastmoneystatementimport.id", index=True)
    sync_run_id: str = Field(default="", foreign_key="eastmoneytradesyncrun.id", index=True)
    account_label: str = Field(default="", index=True)
    source: str = Field(default="pdf_statement", index=True)
    source_key: str = Field(index=True)
    flow_date: str = Field(default="", index=True)
    flow_category: str = Field(default="", index=True)
    market: str = Field(default="", index=True)
    security_code: str = Field(default="", index=True)
    security_name: str = Field(default="", index=True)
    quantity: str = Field(default="")
    price: str = Field(default="")
    occurrence_amount: str = Field(default="")
    fee: str = Field(default="")
    stamp_tax: str = Field(default="")
    transfer_fee: str = Field(default="")
    fund_balance: str = Field(default="")
    currency: str = Field(default="人民币", index=True)
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    raw_text: str = Field(default="", sa_column=Column(Text))
    quantity_value: Optional[float] = Field(default=None, index=True)
    price_value: Optional[float] = Field(default=None, index=True)
    occurrence_amount_value: Optional[float] = Field(default=None, index=True)
    fee_value: Optional[float] = Field(default=None, index=True)
    stamp_tax_value: Optional[float] = Field(default=None, index=True)
    transfer_fee_value: Optional[float] = Field(default=None, index=True)
    fund_balance_value: Optional[float] = Field(default=None, index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

# --- Note Models ---

class NoteNode(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    # Runtime migrations rebuild this column as INTEGER; the Python type stays string-tolerant
    # during the legacy_id transition window for old tests/import helpers that construct refs.
    id: Optional[str] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    title: Optional[str] = Field(default="Untitled")
    content: str = Field(default="") # Body encoded according to format_type
    format_type: str = Field(default="html", index=True) # "html" | "markdown" (legacy) | "plate"
    version: int = Field(default=1)
    
    # Visual weight level for notes. Non-memo nodes interpret this exponentially.
    weight: int = Field(default=0)
    
    # Legacy primary type mirror kept for transition compatibility.
    node_type: Optional[str] = Field(default="note", index=True)

    # Legacy weighted type system mirror. New code should prefer note_categories.
    note_types: List[dict] = Field(default_factory=list, sa_column=Column(JSON))

    # New naming-aligned category system. Derived from note_types during transition.
    note_categories: List[dict] = Field(default_factory=list, sa_column=Column(JSON))
    primary_category: Optional[str] = Field(default=None, index=True)

    # Content form: note / document / memo.
    note_form: Optional[str] = Field(default="note", index=True)

    # Semantic kind for specialized note flows. Kept separate from visual type.
    note_kind: Optional[str] = Field(default="note", index=True)
    note_scene: Optional[str] = Field(default="note", index=True)

    # Legacy lifecycle stage mirror kept for transition compatibility.
    node_status: Optional[str] = Field(default="idea", index=True)
    lifecycle_stage: Optional[str] = Field(default="idea", index=True)

    # Legacy per-node color override retained for future migration into tags/types.
    color: Optional[str] = Field(default=None)

    # Independent weight semantics so runtime behavior no longer depends on node_type.
    weight_mode: Optional[str] = Field(default=None, index=True)

    # Private marker for doc-like notes. Kept as int to allow future levels.
    private_level: int = Field(default=0, index=True)
    
    # Visual coordinates for graph are dynamically calculated by frontend layout algorithm
    # No persistent storage for position in backend as requested.
    
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    start_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    
    # Operation logs: list of {"ts": int, "f": str, "v": any}
    history: List[dict] = Field(default=[], sa_column=Column(JSON))

    # Custom attributes: currently stored as list rows [key, type, value], with legacy dict rows tolerated.
    custom_fields: Any = Field(default_factory=list, sa_column=Column(JSON))

class NoteEdge(SQLModel, table=True):
    """
    Directed edge between two NoteNodes.
    """
    __table_args__ = {'extend_existing': True}
    id: Optional[str] = Field(default=None, primary_key=True) # UUID
    user_id: int = Field(foreign_key="user.id", index=True)
    
    source_id: str = Field(index=True)
    target_id: str = Field(index=True)
    
    label: Optional[str] = None # Edge label (optional)
    
    created_at: float = Field(default_factory=time.time)

# --- Pydantic Models for API (Optional, if we want strict separation) ---
# For simplicity, we can reuse SQLModel classes as Pydantic models in FastAPI


class TaskPoolItem(SQLModel, table=True):
    """One durable task of an owner's global task pool (backend/core/task_pool).

    Roots are explicit conversation submissions (immutable ``input_json``);
    subtasks come only from validated planner proposals. ``version`` is the
    compare-and-set token of every state transition.
    """

    __tablename__ = "taskpoolitem"
    __table_args__ = (
        UniqueConstraint("owner_id", "submission_key", name="uq_taskpoolitem_owner_submission"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    owner_id: int = Field(index=True)
    submission_key: Optional[str] = Field(default=None, index=True)
    kind: str = Field(default="submission", index=True)
    root_id: str = Field(default="", index=True)
    parent_id: Optional[str] = Field(default=None, index=True)
    executor: str = Field(default="cc")
    title: str = Field(default="")
    state: str = Field(default="planning", index=True)
    wait_reason: str = Field(default="")
    input_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    input_hash: str = Field(default="")
    document_id: Optional[str] = Field(default=None, index=True)
    conversation_id: Optional[str] = Field(default=None, index=True)
    round_id: Optional[str] = Field(default=None, index=True)
    workspace: str = Field(default="")
    depends_on: list = Field(default_factory=list, sa_column=Column(JSON))
    resources: list = Field(default_factory=list, sa_column=Column(JSON))
    plan_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    input_artifacts: list = Field(default_factory=list, sa_column=Column(JSON))
    outputs_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    session_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    attempts_json: list = Field(default_factory=list, sa_column=Column(JSON))
    checkpoints_json: list = Field(default_factory=list, sa_column=Column(JSON))
    attempt_count: int = Field(default=0)
    resume_count: int = Field(default=0)
    handoff_count: int = Field(default=0)
    resume_limit: int = Field(default=2)
    handoff_limit: int = Field(default=1)
    deadline_at: Optional[float] = Field(default=None)
    retry_at: Optional[float] = Field(default=None, index=True)
    error: str = Field(default="")
    attention_reason: str = Field(default="")
    answer_state: str = Field(default="")
    version: int = Field(default=1)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)
    started_at: Optional[float] = Field(default=None)
    finished_at: Optional[float] = Field(default=None)


class TaskPoolEvent(SQLModel, table=True):
    """Durable outbox of task-pool events; the supervisor consumes them."""

    __tablename__ = "taskpoolevent"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(index=True)
    task_id: str = Field(default="", index=True)
    kind: str = Field(index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)
    processed_at: Optional[float] = Field(default=None, index=True)


class TaskPoolLock(SQLModel, table=True):
    """Held canonical resource claim of a running task attempt."""

    __tablename__ = "taskpoollock"
    __table_args__ = {"extend_existing": True}

    resource_key: str = Field(primary_key=True)
    task_id: str = Field(primary_key=True)
    mode: str = Field(default="write")
    attempt: int = Field(default=0)
    acquired_at: float = Field(default_factory=time.time)


class TaskPlannerSetting(SQLModel, table=True):
    """Per-owner planner backend and the single active planner run."""

    __tablename__ = "taskplannersetting"
    __table_args__ = {"extend_existing": True}

    owner_id: int = Field(primary_key=True)
    backend: str = Field(default="cc")
    ollama_model: str = Field(default="")
    allow_paid_fallback: bool = Field(default=False)
    max_parallel: int = Field(default=2)
    planner_run: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: float = Field(default_factory=time.time)


# --- Sealed Docs ---

class SealedDoc(SQLModel, table=True):
    """Sensitive Markdown kept out of notes, search, vectors and AI flows."""
    __tablename__ = "sealeddoc"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    slug: str = Field(index=True, unique=True)
    title: str = Field(default="")
    content_encrypted: str = Field(default="", sa_column=Column(Text))
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class SealedDocPickupCode(SQLModel, table=True):
    """One-shot, time-limited pickup code; only the sha256 is stored."""
    __tablename__ = "sealeddocpickupcode"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    doc_id: str = Field(foreign_key="sealeddoc.id", index=True)
    code_hash: str = Field(index=True, unique=True)
    note: str = Field(default="")
    created_by: str = Field(default="")
    created_at: float = Field(default_factory=time.time)
    expires_at: float = Field(index=True)
    used_at: Optional[float] = Field(default=None)
    used_ip: str = Field(default="")
    revoked_at: Optional[float] = Field(default=None)
