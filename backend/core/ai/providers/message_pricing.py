"""按已核实的官方 Standard API 价粗估等价用量价值，不代表订阅或渠道实际扣款。

灵网会话由宿主补报价，宿主不再依赖旧版 lingnet 包。价格只在后端维护；
未知型号或缺少输入/输出统计时不猜填。来源见各供应商常量；核对日期 2026-11-30。
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from backend.core.reference_data.china_calendar import CHINA_TZ

SOURCE = 'https://developers.openai.com/api/docs/pricing'
AS_OF = '2026-11-17'
CLAUDE_SOURCE = 'https://platform.claude.com/docs/en/build-with-claude/prompt-caching'
# USD / 百万 tokens：普通输入、缓存读取、短效缓存写入、输出。
STANDARD_USD = {
    'gpt-6.2-sol': (2.0, 0.1, 2.5, 10.0),
    'gpt-6.2-astra': (8.0, 0.4, 10.0, 40.0),
    'gpt-6-astra': (10.0, 1.0, 12.5, 50.0),
    'gpt-6.1-sol': (2.0, 0.1, 2.5, 10.0),
    'gpt-6.1-terra': (1.0, 0.05, 1.25, 5.0),
    'gpt-6-luna': (0.1, 0.01, 0.125, 0.5),
    # 历史型号单独核对 /models/gpt-6-sol，不能沿用 6.1 的缓存费率。
    'gpt-6-sol': (2.0, 0.2, 2.5, 10.0),
}
# Exact model IDs only: cache-read discounts vary even within the same vendor.
CLAUDE_USD = {
    'claude-opus-5-5': (4.0, .2, 5.0, 20.0),
    'claude-sonnet-5-5': (2.0, .1, 2.5, 10.0),
    'claude-fable-5-1': (10.0, .25, 12.5, 50.0),
    'claude-opus-4-6': (5.0, .5, 6.25, 25.0),
    'claude-sonnet-4-6': (3.0, .3, 3.75, 15.0),
    'claude-sonnet-4-5': (3.0, .3, 3.75, 15.0),
    'claude-haiku-4-5': (1.0, .1, 1.25, 5.0),
}
# DeepSeek Standard prices are time-dependent: peak is listed, off-peak is half.
# USD / 百万 tokens，忙时：缓存未命中输入、缓存命中输入、输出。官方未单列缓存写入费。
DEEPSEEK_PEAK_USD = {
    'deepseek-flash': (0.3, 0.006, 1.2),
    'deepseek-v4.1-flash': (0.3, 0.006, 1.2),
    'deepseek-v4-flash': (0.3, 0.006, 1.2),
    'deepseek-v4-flash-vision-exp': (0.3, 0.006, 1.2),
    'deepseek-v4-pro': (1.32, 0.044, 3.96),
}
DEEPSEEK_SOURCE = 'https://api-docs.deepseek.com/quick_start/pricing'
DEEPSEEK_AS_OF = '2026-11-30'


def _valid(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _deepseek_moment(at: Any) -> dt.datetime | None:
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at) or at < 0:
        return None
    return dt.datetime.fromtimestamp(at / 1000, tz=CHINA_TZ)


def _deepseek_peak(phase: str | None, at: Any) -> bool | None:
    """Return peak state from the host's holiday-aware phase, or a weekday UTC fallback."""
    if phase in ('peak', 'offpeak'):
        return phase == 'peak'
    moment = _deepseek_moment(at)
    if moment is None:
        return None
    utc = moment.astimezone(dt.timezone.utc)
    if utc.weekday() >= 5:
        return False
    minutes = utc.hour * 60 + utc.minute
    # 01:00–04:00 and 06:00–10:00 UTC, Monday–Friday.
    return 60 <= minutes < 240 or 360 <= minutes < 600


def estimate_token_cost(model: str, tokens: dict[str, Any] | None, *, research: bool = True,
                        phase: str | None = None, at: Any = None) -> dict[str, Any] | None:
    """输入包含缓存部分；缓存读/写各扣一次，避免将同一 token 重复计费。

    缺缓存细分时按普通输入估计；不假定整轮输入都属于单次长上下文请求。
    DeepSeek 使用官方忙/闲时价，调用方应按消息时间传入 phase；未传时用 UTC
    工作日时段兜底，且不臆测中国法定节假日。宿主不启用价格研究目录，未知型号
    直接返回 None，与旧版未配置目录时的行为一致。
    """
    deepseek = model in DEEPSEEK_PEAK_USD
    claude = model in CLAUDE_USD
    peak = None
    if deepseek:
        peak = _deepseek_peak(phase, at)
        if peak is None:
            return None
        miss, hit, output = DEEPSEEK_PEAK_USD[model]
        if not peak:
            miss, hit, output = miss / 2, hit / 2, output / 2
        # DeepSeek 没有独立的缓存写入费；未命中输入（含写入）统一按未命中价。
        rates = (miss, hit, miss, output)
    else:
        rates = CLAUDE_USD.get(model) if claude else STANDARD_USD.get(model)
    if rates is None or not tokens or tokens.get('incomplete'):
        return None
    if not all(_valid(tokens.get(key)) for key in ('input', 'output')):
        return None
    inputs, outputs = tokens['input'], tokens['output']
    cached = tokens.get('cached_input', 0)
    writes = tokens.get('cache_write_input', 0)
    long_writes = tokens.get('cache_write_long_input', 0)
    if not all(_valid(value) for value in (cached, writes, long_writes)) or cached + writes > inputs or long_writes > writes:
        return None
    input_rate, cached_rate, write_rate, output_rate = rates
    long_rate = input_rate if deepseek else input_rate * (2 if claude else 2.5)
    short_minutes = 5 if claude else 30
    long_minutes = 60 if claude else 720

    def duration(minutes: int) -> str:
        return f'{minutes // 60} 小时' if minutes % 60 == 0 else f'{minutes} 分钟'

    source = DEEPSEEK_SOURCE if deepseek else CLAUDE_SOURCE if claude else SOURCE
    as_of = DEEPSEEK_AS_OF if deepseek else AS_OF
    if model in ('gpt-6.2-sol', 'gpt-6.2-astra'):
        source, as_of = f'https://developers.openai.com/api/docs/models/{model}.md', '2026-11-18'
    # Amount and detail share these disjoint components. Clients only convert
    # currency/format numbers; they do not implement another billing formula.
    complete = 'cached_input' in tokens and ('cache_write_input' in tokens or deepseek)

    def component(kind: str, label: str, count: float | None, rate: float) -> dict[str, Any]:
        return {'kind': kind, 'label': label, 'tokens': count,
                'usd': count * rate / 1_000_000 if count is not None else None}

    breakdown = [
        component('input', '普通输入（缓存未命中）' if deepseek else '普通输入' if complete else '普通输入（估算）',
                  inputs - cached - writes, input_rate),
        component('cached_input', '缓存命中', cached if 'cached_input' in tokens else None, cached_rate),
    ]
    if deepseek:
        if 'cache_write_input' in tokens:
            breakdown.append(component('cache_write_input', '缓存写入（按未命中输入）', writes, write_rate))
    elif long_writes:
        breakdown.extend([
            component('cache_write_input', f'缓存写入（{duration(short_minutes)}）', writes - long_writes, write_rate),
            component('cache_write_long_input', f'缓存写入（{duration(long_minutes)}）', long_writes, long_rate),
        ])
    else:
        breakdown.append(component('cache_write_input', '缓存写入', writes if 'cache_write_input' in tokens else None, write_rate))
    breakdown.append(component('output', '输出', outputs, output_rate))
    usd = sum(part['usd'] or 0 for part in breakdown)
    # Local shell/MCP calls are not automatically priced API tool calls. Native
    # tool charges are currently unavailable; never manufacture a zero or infer
    # a charge from the number of UI tool cards.
    breakdown.append({'kind': 'tools', 'label': '工具附加费', 'tokens': None, 'usd': None})
    assumptions = []
    if tokens.get('scope') == 'main-loop':
        assumptions.append('仅统计主会话用量；子代理费用未包含')
    if deepseek:
        period = '忙时' if peak else '闲时'
        moment = _deepseek_moment(at)
        if moment is not None:
            assumptions.append(f'按 {moment:%Y-%m-%d %H:%M} 北京时间的{period}价估算')
        else:
            assumptions.append(f'按当前{period}价估算')
        if phase not in ('peak', 'offpeak') and moment is not None:
            assumptions.append('峰谷按 UTC 工作日时段判断，未核对中国法定节假日')
        assumptions.append('按消息时间所在忙/闲时段统一估价，跨时段请求未拆分')
        if 'cache_write_input' in tokens and writes:
            assumptions.append('DeepSeek 无独立缓存写入费，缓存写入按未命中输入价计')
        if 'cached_input' not in tokens:
            assumptions.append('缺少缓存命中统计，输入按未命中价估计')
    else:
        if 'cached_input' not in tokens or 'cache_write_input' not in tokens:
            assumptions.append('缺报的缓存部分按普通输入估计')
        if writes and 'cache_write_long_input' not in tokens:
            assumptions.append(f'缓存写入未报时长，按{duration(short_minutes)}价估计')
    return {'usd': round(usd, 10), 'model': model, 'basis': 'api-standard',
            'source': source, 'as_of': as_of,
            'rates': {'input': input_rate, 'cached_input': cached_rate, 'cache_write_input': write_rate,
                      'cache_write_long_input': long_rate, 'output': output_rate},
            'cache_known': 'cached_input' in tokens and ('cache_write_input' in tokens or deepseek),
            'breakdown': breakdown,
            'assumptions': assumptions}
