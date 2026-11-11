"""Durable official-account reads over the normal local-job runtime.

The GUI provider owns identity checks, desktop leases and cleanup. The job
stores a bounded manifest; full article bodies live once in the article cache.
Cancellation is checked while waiting for the desktop, before GUI input and between articles. No subscriptions,
messages or generated summaries are produced by this read job.
"""
from __future__ import annotations

import re


def run_official_articles(context, payload: dict) -> dict:
    from backend.core.messaging.wechat_social import read_latest_official_articles, validate_official_target

    name = payload.get('name')
    username = payload.get('expected_username')
    count = payload.get('max_items', 3)
    validate_official_target(name, username, count)
    if username is None:
        raise ValueError('必须指定已核验的公众号 gh_ ID')
    account = payload.get('account_id')
    if not isinstance(account, str) or not re.fullmatch(r'wxid_[A-Za-z0-9]+', account):
        raise ValueError('必须指定操作微信账号 wxid')
    context.raise_if_cancelled()
    context.heartbeat(stage='official-profile', message=f'正在核验公众号「{name}」',
                       progress_current=0, progress_total=count)

    def progress(current, total, title):
        context.heartbeat(stage='official-articles',
            message=f'正在读取：{title}' if title else '文章原文已归档',
            progress_current=current, progress_total=total)

    result = read_latest_official_articles(name, sender_account_id=account,
        expected_username=username, max_items=count,
        cancel_check=context.raise_if_cancelled, progress=progress)
    if result.get('complete') is False:
        context.heartbeat(stage='official-partial', message='部分文章已归档；其余读取失败，见结果清单',
                          progress_current=len(result['articles']), progress_total=count)
    return {**result, 'account_id': account,
            'articles': [{**{k: v for k, v in item.items() if k != 'text'},
                          'text_chars': len(item.get('text') or '')} for item in result['articles']]}
