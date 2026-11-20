"""Attendance persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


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

