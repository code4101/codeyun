"""Computer Use 测评哪次运行算有效：测评脚本（scripts/computer_use/harbor_model_run.py）和题目页统计共用这一份规则。

规范照 Terminal-Bench / Artificial Analysis：时限照题包 task.toml，超时按 agent 留下的结果判分、算正常一次；
只有基础设施问题作废、补跑：看门狗判的卡死或渠道零输出（watchdog.json）、渠道零输出占一半以上或结尾连续零输出、其他报错。
甲方口径是每题 rollout 5 次：每个模型只取最早的 ROLLOUTS 次有效运行计入均分。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

ROLLOUTS = 5
EMPTY_STREAK = 20  # 连续这么多步模型零输出，算渠道失败


def real_steps(trial: Path) -> tuple[int, int, int]:
    """(有输出的步数, 零输出的步数, 结尾连续零输出的步数)。"""
    try:
        steps = json.loads((trial / "agent/trajectory.json").read_text()).get("steps", [])
    except (OSError, ValueError):
        return 0, 0, 0
    zero = [(s.get("metrics") or {}).get("completion_tokens") == 0 for s in steps]
    streak = 0
    for z in reversed(zero):
        if not z:
            break
        streak += 1
    return len(steps) - sum(zero), sum(zero), streak


API_WAIT_VOID = 5  # 超时的运行里等接口累计这么多分钟以上，算渠道拖的，作废补跑


def api_wait_minutes(trial: Path) -> int:
    """patient_terminus 等接口恢复的分钟数：每次等待重试在 trial.log 记一行，间隔 1 分钟。"""
    try:
        return (trial / "trial.log").read_text(errors="replace").count("模型接口不可用")
    except OSError:
        return 0


def trial_status(trial: Path) -> tuple[str, str, Optional[float]]:
    """("有效" 或 "作废", 作废原因, reward)。"""
    watchdog = trial / "watchdog.json"
    if watchdog.exists():
        return "作废", json.loads(watchdog.read_text())["reason"], None
    try:
        d = json.loads((trial / "result.json").read_text())
    except (OSError, ValueError):
        return "作废", "没有跑完", None
    exc = (d.get("exception_info") or {}).get("exception_type")
    reward = ((d.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    real, zero, streak = real_steps(trial)
    if exc == "AgentTimeoutError" and api_wait_minutes(trial) >= API_WAIT_VOID:
        return "作废", f"超时，其中等模型接口约 {api_wait_minutes(trial)} 分钟", reward
    if exc and (exc != "AgentTimeoutError" or reward is None):
        return "作废", f"出错 {exc}", reward
    if zero >= max(real, 1) or streak >= EMPTY_STREAK:
        return "作废", f"渠道无输出：{zero}/{real + zero} 步零输出", reward
    if reward is None:
        return "作废", "没有判分", None
    return "有效", "", reward


# 难度初筛：每版题按顺序各跑 1 次，第 1 次就不达标的不必跑满 5 次（第 1 次当 5 次均分的预估），省 API。
QWEN = "qwen3.8-max"
FRONTIER = ("claude-opus-5-5", "gpt-6-astra")
PASS_LINE = 0.4   # 甲方合格线：qwen 5 次均分 ≤ 它，前沿任一 5 次均分 > 它


def screen_verdict(scores: dict[str, list[float]]) -> tuple[str, str]:
    """按已计入的成绩（按时间先后）判难度：("太简单" / "太难" / "待测" / "达标", 说明)。

    初筛：先 qwen 跑 1 次，> PASS_LINE 太简单、加难；≤ 才让两个前沿模型并行各跑 1 次，都 ≤ PASS_LINE 太难、降难；
    三个的第 1 次都达标才各补满 ROLLOUTS 次，跑满后按甲方标准看均分。"""
    q = scores.get(QWEN, [])
    front = {m: scores.get(m, []) for m in FRONTIER}
    if len(q) >= ROLLOUTS and all(len(xs) >= ROLLOUTS for xs in front.values()):
        qm = sum(q[:ROLLOUTS]) / ROLLOUTS
        if qm > PASS_LINE:
            return "太简单", f"qwen 5 次均分 {qm:.2f} > {PASS_LINE}，加难出新版"
        if all(sum(xs[:ROLLOUTS]) / ROLLOUTS <= PASS_LINE for xs in front.values()):
            return "太难", f"前沿模型 5 次均分都 ≤ {PASS_LINE}，降难度或核对题目"
        return "达标", "5 次均分满足甲方标准"
    if not q:
        return "待测", "先跑 1 次 qwen"
    if q[0] > PASS_LINE:
        return "太简单", f"qwen 第 1 次 {q[0]:.2f} > {PASS_LINE}，加难出新版"
    if not all(front.values()):
        return "待测", "qwen 第 1 次达标，两个前沿模型各跑 1 次"
    if all(xs[0] <= PASS_LINE for xs in front.values()):
        return "太难", f"前沿模型第 1 次都 ≤ {PASS_LINE}，降难度或核对题目"
    return "待测", "第 1 次都达标，三个模型各补满 5 次"
