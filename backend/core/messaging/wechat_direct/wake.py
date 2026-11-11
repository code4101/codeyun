"""唤醒：群里真 @ 后的 wake_minutes 内，新消息由本地 qwen 判断是否隐含对机器人的 @。

截止时间由 DirectStore 持久化，服务重载不打断仍有效的跟聊窗口。
"""
from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)

WAKE_MODEL = 'qwen3.5:4b-instruct'
WAKE_TIMEOUT_SECONDS = 15
WAKE_RETRY_SECONDS = 30
WAKE_SYSTEM = ('结合机器人上一条回复，判断新消息是否对机器人说话：追问、交办、接梗调侃判是。'
               '引用仅标识材料来源；引用群友文件要求你下载阅读、纠正你没看上下文，也判是。'
               '感谢附和、群友互聊判否。wxid是发送者标识。只输出一个字：是或否。')
WAKE_USER = '机器人叫「{bot_name}」。\n机器人上一条回复：{last_reply}\n\n最近的群聊：\n{recent}\n\n新消息：\n{message}'


def qwen_judge(system: str, user: str, *, timeout: float = WAKE_TIMEOUT_SECONDS) -> str:
    from backend.core.ai.chat import chat_with_provider
    response = chat_with_provider(provider_id='ollama', model=WAKE_MODEL, thinking=False, system_prompt=system,
                                  messages=[{'role': 'user', 'content': user}], timeout_seconds=timeout,
                                  temperature=0)  # 判断题要稳定：同样输入同样结论
    return str(response.get('content') or '')


def ask(judge, *, bot_name: str, last_reply: str, recent: list[str], message: str) -> bool | None:
    """是/否为判断结果；异常、超时或无效输出为 None，交由 worker 退避重试。"""
    user = WAKE_USER.format(bot_name=bot_name, last_reply=(last_reply or '（无）')[:200],
                            recent='\n'.join(recent[-5:]) or '（无）', message=message)
    try:
        answer = judge(WAKE_SYSTEM, user, timeout=WAKE_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.warning('wechat direct wake judge unavailable: %s', exc)
        return None
    first = str(answer).strip()[:1]
    return True if first == '是' else False if first == '否' else None


def mentions_someone_else(event: dict, account_id: str) -> bool:
    """原生 @ 了别人而没有 @ 机器人：直接判否，不调 qwen。"""
    mentions = set(event.get('mentions') or [])
    return bool(mentions) and account_id not in mentions


class WakeState:
    """唤醒截止时间（墙钟秒）；每次交互重新计满。"""

    def __init__(self):
        self.until = 0.0

    def touch(self, at: float, minutes: int):
        if minutes > 0:
            self.until = max(self.until, at + minutes * 60)

    def awake(self, at: float) -> bool:
        return at < self.until

    def status(self, now: float, minutes: int) -> dict:
        if minutes <= 0:
            return {'enabled': False}
        remaining = self.until - now
        return {'enabled': True, 'remaining_minutes': math.ceil(remaining / 60) if remaining > 0 else 0}
