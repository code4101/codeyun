"""One grant resolver for every shared resource (documents, graphs, ...).

Grants are ResourceAccessGrant rows: subject key → role. Subjects are a user
(``user:<id>``), every signed-in user (``authenticated``) and guests
(``anonymous``). Roles encode the stacked functions: viewer = 查看,
editor = 编辑 (含查看), manager = 管理; ``deny`` on a user removes that user
even when a shared subject would let them in, while ``deny`` on a shared
subject only cancels an inherited grant for that subject.

A caller's role is the highest role among their subjects, so functions granted
through different subjects stack. Ownership and domain inheritance (e.g. a graph
lending its grants to the documents it references) are supplied by callers as
``owner`` / ``inherited``; an own grant overrides the inherited one for the same
subject.
"""
from __future__ import annotations

from typing import Iterable, Literal, Mapping

from backend.models import User

Role = Literal['deny', 'viewer', 'editor', 'manager']
ROLE_RANK: dict[str, int] = {'deny': 0, 'viewer': 1, 'editor': 2, 'manager': 3}
ANONYMOUS = 'anonymous'
AUTHENTICATED = 'authenticated'
SHARED_SUBJECTS = (AUTHENTICATED, ANONYMOUS)
# Function → minimum role. 编辑含查看; 管理 (sharing) is the owner's unless granted explicitly.
FUNCTIONS: dict[str, str] = {'view': 'viewer', 'edit': 'editor', 'manage': 'manager'}


def user_subject(user_id: int) -> str:
    return f'user:{user_id}'


def subject_keys(user: User | None) -> list[str]:
    """The caller's subjects, most specific first."""
    return [ANONYMOUS] if user is None else [user_subject(user.id), AUTHENTICATED, ANONYMOUS]


def normalize_role(value: object) -> str | None:
    role = str(value or '').strip()
    return role if role in ROLE_RANK else None


def merge_inherited(sources: Iterable[Mapping[str, str]], cap: str = 'editor') -> dict[str, str]:
    """Union of several parents' grants: per subject the highest role, capped (a parent's
    manager does not manage the child). Parent denies are not inherited: they only
    remove somebody from that parent."""
    merged: dict[str, str] = {}
    for grants in sources:
        for subject, value in grants.items():
            role = normalize_role(value)
            if role is None or role == 'deny':
                continue
            role = min(role, cap, key=ROLE_RANK.__getitem__)
            if ROLE_RANK[role] > ROLE_RANK.get(merged.get(subject, ''), 0):
                merged[subject] = role
    return merged


def effective_grants(own: Mapping[str, str], inherited: Mapping[str, str] | None = None) -> dict[str, str]:
    """Own grants override inherited ones subject by subject."""
    return {**(inherited or {}), **own}


def resolve_role(grants: Mapping[str, str], user: User | None, *, owner: bool = False,
                 inherited: Mapping[str, str] | None = None) -> str | None:
    """Caller's role, or None when no subject of theirs is granted anything."""
    if owner:
        return 'manager'
    effective = effective_grants(grants, inherited)
    keys = subject_keys(user)
    if user is not None and normalize_role(effective.get(keys[0])) == 'deny':
        return 'deny'
    roles = [role for key in keys if (role := normalize_role(effective.get(key))) is not None]
    allowed = [role for role in roles if role != 'deny']
    if allowed:
        return max(allowed, key=ROLE_RANK.__getitem__)
    return 'deny' if roles else None


def role_allows(role: str | None, required: str) -> bool:
    role = normalize_role(role)
    return role is not None and ROLE_RANK[role] >= ROLE_RANK[required]


def capabilities(role: str | None, user: User | None = None) -> dict[str, bool]:
    """Functions a role grants; guests never edit or manage."""
    return {name: role_allows(role, minimum) and (name == 'view' or user is not None)
            for name, minimum in FUNCTIONS.items()}
