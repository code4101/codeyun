"""OpenCode Go 对 DeepSeek 模型的忙闲计价。

OpenCode Go 的公开模型目录（https://opencode.ai/zen/go/v1/models）为
DeepSeek 型号标注了 ``cost.multipliers``：UTC 周一至周五 01:00–04:00、
06:00–10:00 价格系数为 2，其余时段为基础价。换算成北京时间正好是
工作日 09:00–12:00、14:00–18:00，与 DeepSeek 官方忙时窗口相同。

它与 DeepSeek 官方规则的关键差异：OpenCode Go 只按 UTC 星期判断，
不排除中国法定节假日；因此调休、节假日的工作日仍可能处于加成时段。
本模块只描述 OpenCode Go 自己的规则，不读取中国日历。
"""
from __future__ import annotations

import datetime as dt

from backend.core.ai.providers.deepseek_pricing import price_phase_label

# (开始, 结束)，UTC，左闭右开。
OPENCODE_PEAK_WINDOWS_UTC: tuple[tuple[dt.time, dt.time], ...] = (
    (dt.time(1, 0), dt.time(4, 0)),
    (dt.time(6, 0), dt.time(10, 0)),
)
OPENCODE_PEAK_FACTOR = 2.0
# 用于在界面说明里把 UTC 窗口投影成北京时间。
_CHINA_OFFSET = dt.timedelta(hours=8)


def opencode_go_peak(moment: dt.datetime | None = None) -> bool:
    """判断一个时刻是否落在 OpenCode Go 的 DeepSeek 加成窗口内。"""
    utc = (moment or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    if utc.weekday() >= 5:
        return False
    clock = utc.time()
    return any(start <= clock < end for start, end in OPENCODE_PEAK_WINDOWS_UTC)


def _beijing_window(start: dt.time, end: dt.time) -> str:
    begin = (dt.datetime.combine(dt.date(2000, 1, 1), start) + _CHINA_OFFSET).time()
    finish = (dt.datetime.combine(dt.date(2000, 1, 1), end) + _CHINA_OFFSET).time()
    return f"{begin.strftime('%H:%M')}–{finish.strftime('%H:%M')}"


def opencode_go_phase_status(moment: dt.datetime | None = None) -> dict[str, str]:
    """供供应选择器展示的 OpenCode Go DeepSeek 忙闲状态。"""
    peak = opencode_go_peak(moment)
    utc_windows = "、".join(f"{start.strftime('%H:%M')}–{end.strftime('%H:%M')}" for start, end in OPENCODE_PEAK_WINDOWS_UTC)
    beijing_windows = "、".join(_beijing_window(start, end) for start, end in OPENCODE_PEAK_WINDOWS_UTC)
    schedule = (
        f"UTC 周一至周五 {utc_windows}（北京时间 {beijing_windows}）为忙时，价格是闲时的 2 倍；"
        f"其余时段为闲时，价格是忙时的 {round(10 / OPENCODE_PEAK_FACTOR, 1):g} 折；"
        "只按 UTC 星期判断，不随中国法定节假日调整。"
    )
    current = "当前为忙时，价格是闲时的 2 倍。" if peak else "当前为闲时，价格是忙时的 5 折。"
    return {
        "phase": "peak" if peak else "offpeak",
        "phase_label": price_phase_label("peak" if peak else "offpeak", OPENCODE_PEAK_FACTOR),
        "phase_title": f"OpenCode Go 的 DeepSeek 模型{current}{schedule}",
    }
