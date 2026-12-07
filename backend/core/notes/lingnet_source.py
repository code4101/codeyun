"""宿主读取灵网原生工作区的只读来源。

灵网启用后由它保存会话与执行记录，宿主不再读取旧版存储；这里只调用它对
宿主开放的日记与工时接口，用本机管理员会话代表当前进程取数。
"""
from __future__ import annotations

from typing import Any


class LingnetSourceError(RuntimeError):
    """灵网接口返回失败；保留状态码，调用方据此区分未授权与服务不可用。"""

    def __init__(self, status: int, detail: str):
        super().__init__(f'灵网数据读取失败（{status}）：{detail[:300]}')
        self.status = status


def active() -> bool:
    """灵网原生工作区已接管会话后，旧版存储只是历史，不再作为数据来源。"""
    from backend.core.runtime.lingnet_service import release_mode
    return release_mode() in ('enabled', 'primary')


def get_json(path: str, params: dict[str, str], *, timeout: float = 120) -> dict[str, Any]:
    """读取灵网对宿主开放的数据接口；失败时抛出带状态码的异常。"""
    import httpx
    from backend.core.runtime.lingnet_service import MOUNT, ORIGIN

    url = f'{ORIGIN}{MOUNT}{path}'
    def bearer():
        if path != '/api/host/native-owner':
            return system_token()
        # Native permissions are bound to the owner's immutable ID. A different
        # administrator may read shared reports, but cannot attest this identity.
        from backend.core.access.auth import create_local_owner_session
        try:
            owner = create_local_owner_session(username='code4101', expires_minutes=5)
        except ValueError as error:
            raise LingnetSourceError(403, '本机所有者未启用') from error
        if str(owner['user_id']) != params.get('id'):
            raise LingnetSourceError(403, '本机所有者身份不匹配')
        return owner['access_token']

    response = httpx.get(url, params=params, headers={'Authorization': 'Bearer ' + bearer()},
                         trust_env=False, timeout=timeout)
    if response.status_code == 401:
        response = httpx.get(url, params=params, headers={'Authorization': 'Bearer ' + bearer()},
                             trust_env=False, timeout=timeout)
    if response.status_code >= 400:
        raise LingnetSourceError(response.status_code, response.text)
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError('灵网数据接口返回格式无效')
    return payload


def system_token() -> str:
    """本机管理员会话让宿主读取共享的每日清单。"""
    from sqlmodel import Session, select
    from backend.core.access.auth import create_local_owner_session
    from backend.db import engine
    from backend.models import User

    with Session(engine) as session:
        user = session.exec(
            select(User)
            .where(User.is_active == True)  # noqa: E712
            .where(User.is_superuser == True)  # noqa: E712
            .order_by(User.id)
        ).first()
    if user is None:
        raise RuntimeError('没有可用的超级管理员账号读取灵网数据')
    return create_local_owner_session(username=user.username, expires_minutes=10)['access_token']
