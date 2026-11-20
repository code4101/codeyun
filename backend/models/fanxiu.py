"""Fanxiu persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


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

