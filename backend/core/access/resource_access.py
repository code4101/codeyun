"""One grant resolver for every shared resource (documents, graphs, ...).

Grants are ResourceAccessGrant rows: subject key → capabilities. Subjects are a
user (``user:<id>``), every signed-in user (``authenticated``) and guests
(``anonymous``); groups are reserved. Capabilities are the functions a resource
type declares (查看 view, 下载 download, 编辑 edit, 管理 manage). A row whose
``capabilities`` column is NULL keeps meaning its legacy ``role``:
deny → nothing, viewer → 查看+下载, editor → viewer+编辑, manager → everything.
Writers store both columns (double write) so old readers of ``role`` keep working.

Resolution order: owner → superuser → the user's own explicit deny → union of
the caller's subjects (user, 注册用户, 游客) over own grants layered on inherited
ones (an own grant overrides the inherited one for the same subject, which is
how a document removes something a referencing graph lends it). A deny on a
shared subject only cancels that subject. Guests never get more than 查看/下载.
"""
from __future__ import annotations

from typing import Iterable, Literal, Mapping, Union

from backend.models import User

Role = Literal['deny', 'viewer', 'editor', 'manager']
ROLE_RANK: dict[str, int] = {'deny': 0, 'viewer': 1, 'editor': 2, 'manager': 3}
ANONYMOUS = 'anonymous'
AUTHENTICATED = 'authenticated'
SHARED_SUBJECTS = (AUTHENTICATED, ANONYMOUS)

CAPABILITIES = ('view', 'download', 'edit', 'manage')
Capabilities = frozenset[str]
ROLE_CAPABILITIES: dict[str, Capabilities] = {
    'deny': frozenset(),
    'viewer': frozenset({'view', 'download'}),
    'editor': frozenset({'view', 'download', 'edit'}),
    'manager': frozenset(CAPABILITIES),
}
ALL_CAPABILITIES: Capabilities = ROLE_CAPABILITIES['manager']
GUEST_CAPABILITIES: Capabilities = ROLE_CAPABILITIES['viewer']
# Function → minimum legacy role, for callers still asking in roles.
FUNCTIONS: dict[str, str] = {'view': 'viewer', 'download': 'viewer', 'edit': 'editor', 'manage': 'manager'}

GrantValue = Union[str, Iterable[str]]


def user_subject(user_id: int) -> str:
    return f'user:{user_id}'


def subject_keys(user: User | None) -> list[str]:
    """The caller's subjects, most specific first."""
    return [ANONYMOUS] if user is None else [user_subject(user.id), AUTHENTICATED, ANONYMOUS]


def normalize_role(value: object) -> str | None:
    role = str(value or '').strip()
    return role if role in ROLE_RANK else None


def grant_capabilities(role: object, capabilities: Iterable[str] | None = None) -> Capabilities | None:
    """A row's capabilities: the explicit column when set, else the legacy role. None = no grant."""
    if capabilities is not None:
        caps = {cap for cap in capabilities if cap in CAPABILITIES}
        if caps & {'edit', 'manage'}:
            caps.add('view')  # 编辑/管理 include 查看.
        return frozenset(caps)
    role = normalize_role(role)
    return None if role is None else ROLE_CAPABILITIES[role]


def row_grants(rows: Iterable[object]) -> dict[str, Capabilities]:
    """Subject → capabilities of ResourceAccessGrant-like rows (role + optional capabilities)."""
    result: dict[str, Capabilities] = {}
    for row in rows:
        caps = grant_capabilities(getattr(row, 'role', None), getattr(row, 'capabilities', None))
        if caps is not None:
            result[getattr(row, 'subject_key')] = caps
    return result


def role_of(capabilities: Iterable[str] | None) -> str | None:
    """Legacy role equivalent of a capability set (for the role column and old clients)."""
    if capabilities is None:
        return None
    caps = set(capabilities)
    if 'manage' in caps:
        return 'manager'
    if 'edit' in caps:
        return 'editor'
    return 'viewer' if 'view' in caps else 'deny'


def ordered(capabilities: Iterable[str]) -> list[str]:
    caps = set(capabilities)
    return [cap for cap in CAPABILITIES if cap in caps]


def _as_capabilities(value: GrantValue | None) -> Capabilities | None:
    if value is None:
        return None
    if isinstance(value, str):
        return grant_capabilities(value)
    return grant_capabilities(None, value)


def _as_grants(grants: Mapping[str, GrantValue] | None) -> dict[str, Capabilities]:
    result: dict[str, Capabilities] = {}
    for subject, value in (grants or {}).items():
        caps = _as_capabilities(value)
        if caps is not None:
            result[subject] = caps
    return result


def merge_inherited(sources: Iterable[Mapping[str, GrantValue]],
                    cap: Capabilities = ROLE_CAPABILITIES['editor']) -> dict[str, Capabilities]:
    """Union of several parents' grants per subject, capped (a parent's 管理 does not manage
    the child). Parent denies are not inherited: they only remove somebody from that parent."""
    merged: dict[str, Capabilities] = {}
    for grants in sources:
        for subject, caps in _as_grants(grants).items():
            if caps:
                merged[subject] = merged.get(subject, frozenset()) | (caps & cap)
    return {subject: caps for subject, caps in merged.items() if caps}


def effective_grants(own: Mapping[str, GrantValue], inherited: Mapping[str, GrantValue] | None = None) -> dict[str, Capabilities]:
    """Own grants override inherited ones subject by subject."""
    return {**_as_grants(inherited), **_as_grants(own)}


def resolve_capabilities(grants: Mapping[str, GrantValue], user: User | None, *, owner: bool = False,
                         inherited: Mapping[str, GrantValue] | None = None) -> Capabilities | None:
    """Caller's capabilities; None when no subject of theirs is granted anything, empty when denied."""
    if owner or (user is not None and user.is_superuser):
        return ALL_CAPABILITIES
    effective = effective_grants(grants, inherited)
    keys = subject_keys(user)
    if user is not None and effective.get(keys[0]) == frozenset():
        return frozenset()
    found = [(key, effective[key]) for key in keys if key in effective]
    if not found:
        return None
    caps = frozenset().union(*(value & GUEST_CAPABILITIES if key == ANONYMOUS else value for key, value in found))
    return caps & GUEST_CAPABILITIES if user is None else caps


def resolve_role(grants: Mapping[str, GrantValue], user: User | None, *, owner: bool = False,
                 inherited: Mapping[str, GrantValue] | None = None) -> str | None:
    """Caller's legacy role, or None when no subject of theirs is granted anything."""
    return role_of(resolve_capabilities(grants, user, owner=owner, inherited=inherited))


def role_allows(role: str | None, required: str) -> bool:
    role = normalize_role(role)
    return role is not None and ROLE_RANK[role] >= ROLE_RANK[required]


def capabilities(role: str | None, user: User | None = None) -> dict[str, bool]:
    """Functions a legacy role grants; guests never edit or manage."""
    caps = ROLE_CAPABILITIES.get(normalize_role(role) or 'deny', frozenset())
    if user is None:
        caps = caps & GUEST_CAPABILITIES
    return {name: name in caps for name in CAPABILITIES}
