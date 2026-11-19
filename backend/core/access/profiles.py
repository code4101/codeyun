"""Public account projection and its bounded process-local reset verdict cache."""
import hashlib

from backend.core.access.auth import verify_password
from backend.core.access.avatars import avatar_url
from backend.core.access.password_strength import assess_password
from backend.models import User
from backend.schemas import UserRead


# bcrypt verification costs ~170ms; /auth/me runs on every page load, so the verdict
# is cached per user and password state (keyed by digests, never the plaintext).
_RESET_VERDICTS: dict[tuple[int | None, str], bool | None] = {}


def _password_needs_reset(user: User) -> bool | None:
    # Legacy records may not have a known password. Never report these as safe,
    # nor evaluate a stale plaintext value that no longer matches the login hash.
    if not user.password_plain or user.password_plain == '未知':
        return None
    digest = hashlib.sha256(f'{user.username}|{user.password_plain}|{user.hashed_password}'.encode()).hexdigest()
    key = (user.id, digest)
    if key in _RESET_VERDICTS:
        return _RESET_VERDICTS[key]
    needs_reset = None
    try:
        if verify_password(user.password_plain, user.hashed_password):
            needs_reset = not assess_password(user.password_plain, user.username)['accepted']
    except (ValueError, TypeError):
        pass
    if len(_RESET_VERDICTS) > 4096:
        _RESET_VERDICTS.clear()
    _RESET_VERDICTS[key] = needs_reset
    return needs_reset


def user_profile(user: User) -> UserRead:
    """Project public account fields and the password reset verdict.

    The process-local digest cache belongs to this module. Its key tracks user
    identity and both password representations; an unknown or mismatched legacy
    password remains unknown. Concurrent requests may independently verify the
    same key; this cache is not a single-flight or persistent account store.
    """
    needs_reset = _password_needs_reset(user)
    return UserRead.model_validate(user).model_copy(update={
        'avatar_url': avatar_url(user.id), 'password_needs_reset': needs_reset,
    })
