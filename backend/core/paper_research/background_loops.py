"""随后端常驻的后台循环（如定时采样）：各模块声明 BackgroundLoop，在模块的 background_tasks 里列出，lifespan 中启动、关闭时取消。

声明里带上中文名、节奏和上次运行时间，「集群工具 / 运行管理」页据此统一展示；要跑脚本、可能跑很久的定时任务用 daily_jobs.DailyJob。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BackgroundLoop:
    key: str
    title: str
    #: 节奏的大白话说明，如「每天一次（每小时检查）」
    schedule: str
    run: Callable[[], Awaitable[None]]
    #: 上次真正干活的时间（本地 ISO），不知道就返回 None
    last_run: Callable[[], str | None] = lambda: None
    #: 下次大约什么时候干活（本地 ISO），不知道就返回 None
    next_run: Callable[[], str | None] = lambda: None
    #: 手动立即跑一次；没有就不提供「立即运行」
    run_once: Callable[[], Any] | None = None
    page: str = ""
