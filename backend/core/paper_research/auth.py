"""迁入模块复用 CodeYun 的身份和管理权限，不携带 CodeHub 登录态。"""
from backend.core.access.auth import (
    get_current_active_superuser as get_current_active_admin,
    get_optional_current_user_from_token as get_optional_current_user,
)


def is_admin(user) -> bool:
    return bool(user and user.is_superuser)
