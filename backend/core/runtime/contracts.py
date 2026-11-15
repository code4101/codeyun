"""运行管理跨入口请求契约；设备转发与本机 HTTP 共用，不随适配层替换。

next_run_at 缺省时由提供方按策略重算，显式 null 清空指定时间。调用方必须保留
model_fields_set，远端转发使用 exclude_unset=True，不能提前补齐默认值。
本模块仅定义数据结构，不持有或启动运行时。
"""
from pydantic import BaseModel


class RuntimeJobToggleRequest(BaseModel):
    enabled: bool


class RuntimeJobScheduleRequest(BaseModel):
    schedule_policy: dict | None = None
    next_run_at: str | None = None


class RuntimeItemAutostartRequest(BaseModel):
    enabled: bool
