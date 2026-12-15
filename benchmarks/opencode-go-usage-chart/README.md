# CodeYun Bench · OpenCode Go 用量变化图

用一段真实的 OpenCode Go1 用量切片，考察从原始多窗口配额记录到可读走势图的取舍与表达。

## 题目包

- `materials/opencode_go1_usage.json`：OpenCode Go1 在 2026-11-13 12:00:15 至 2026-12-15 14:00:05 的 752 条原始历史采样。
- `task/instruction.md`：简短题面，只提出图表目标，不提供任何可视化。
- `task/tests/check_output.py`：检查产物是否离线自包含，以及是否包含三个窗口和基准虚线。

## 数据说明

每条快照保留原始字段：`observed_at` 为采样时间，`rolling`、`weekly`、`monthly` 是各周期的剩余百分比（100 表示满额），对应的 `*_reset_at` 是该周期下一次重置时刻。切片完整覆盖了月额度耗尽与重置、多次周重置和 5 小时滚动重置的真实变化。

## 素材来源

从本机 OpenCode Go1 历史文件 `codex/opencode_usage_history/fbd3acfcdc68.json` 截取，只保留三个重置字段齐全的连续记录。
