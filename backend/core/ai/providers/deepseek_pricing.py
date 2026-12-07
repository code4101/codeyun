"""DeepSeek 官方闲忙时段判断。

高峰时段（北京时间）：周一至周五（不含中国法定节假日）09:00–12:00、
14:00–18:00；其余时段（周末、法定节假日全天，以及工作日的午休、夜间、
凌晨）为空闲时段。

时段边界采用左闭右开：12:00 已是空闲，14:00 重新进入高峰，18:00 起空闲。

本模块只组合“中国日历工具”的日期事实与上述时段规则，不访问官网，也不
读取余额；日历事实由 backend.core.reference_data.china_calendar 统一提供。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from backend.core.reference_data.china_calendar import CHINA_TZ, ChinaDay, china_day

# (开始, 结束)，左闭右开
PEAK_WINDOWS: tuple[tuple[dt.time, dt.time], ...] = (
    (dt.time(9, 0), dt.time(12, 0)),
    (dt.time(14, 0), dt.time(18, 0)),
)


def is_peak_time(value: dt.time) -> bool:
    """判断一个北京时间是否落在高峰窗口内（不含窗口右边界）。"""
    return any(start <= value < end for start, end in PEAK_WINDOWS)


@dataclass(frozen=True)
class DeepSeekPhase:
    """DeepSeek 当前闲忙状态。"""

    phase: str  # peak | offpeak
    reason: str
    day: ChinaDay


def deepseek_phase(now: dt.datetime | None = None) -> DeepSeekPhase:
    """返回 ``now``（缺省为北京时间现在）的闲忙状态。"""
    day = china_day(now)
    if day.day_status == "rest":
        label = day.holiday_name or "周末"
        return DeepSeekPhase("offpeak", f"{label}全天空闲", day)
    if day.day_status == "unknown" and day.is_weekend:
        # 日历缺失时无法判断是否为调休补班，按周末空闲保守处理。
        return DeepSeekPhase("offpeak", "周末空闲（日历未知，无法判断是否调休补班）", day)

    local = (now or dt.datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
    clock = local.time()
    if is_peak_time(clock):
        reason = "调休补班高峰时段" if day.is_adjusted_workday else "工作日高峰时段"
        return DeepSeekPhase("peak", reason, day)
    if day.day_status == "unknown":
        reason = "按普通工作日时段判断（日历未知）"
    else:
        reason = "调休补班空闲时段" if day.is_adjusted_workday else "工作日空闲时段"
    return DeepSeekPhase("offpeak", reason, day)


def price_phase_label(phase: str, peak_factor: float = 2.0) -> str:
    """以忙时为基准描述价格差：「忙时」「闲时 5 折」，避免同时出现 ×2 和 5 折。

    两个供应都把忙时作为展示基准；闲时价格按忙时折算。这样只出现一个
    2 倍关系，不会被误读成忙时 2 倍、闲时再 5 折的 4 倍关系。
    """
    if phase == "peak":
        return "忙时"
    discount = round(10 / peak_factor, 1) if peak_factor > 0 else 10
    return f"闲时 {discount:g} 折"


def deepseek_phase_status(now: dt.datetime | None = None) -> dict[str, str]:
    """把闲忙判断投影为供应商选择器使用的稳定展示字段。

    规则与日期仍由 :func:`deepseek_phase` 唯一决定；界面只读取这里给出的
    状态、短标签和悬浮说明，避免前后端各写一套时段逻辑。
    """
    phase = deepseek_phase(now)
    current = "当前为忙时，价格是闲时的 2 倍。" if phase.phase == "peak" else "当前为闲时，价格是忙时的 5 折。"
    return {
        "phase": phase.phase,
        "phase_label": price_phase_label(phase.phase),
        "phase_title": (
            f"{phase.reason}。{current}北京时间工作日 09:00–12:00、14:00–18:00 为忙时；"
            "其余时段及中国法定节假日为闲时。"
        ),
    }


def main() -> None:
    import json

    phase = deepseek_phase()
    print(json.dumps({"phase": phase.phase, "reason": phase.reason, "day": phase.day.__dict__},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
