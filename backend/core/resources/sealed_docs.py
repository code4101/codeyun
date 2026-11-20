"""Sealed docs: encrypted sensitive Markdown plus one-shot pickup codes.

Bodies are stored encrypted (``_encrypt_secret``), never versioned, and kept out
of notes, search, vector indexes and AI flows. Pickup codes are stored as
sha256 only; the plaintext is returned once at creation. Never log codes or
document bodies.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from sqlalchemy import update
from sqlmodel import Session, select

from backend.core.access.service_tokens import SERVICE_TOKEN_ALPHABET
from backend.core.ai.chat_user_config import _decrypt_secret, _encrypt_secret
from backend.models import SealedDoc, SealedDocPickupCode


SLUG_PATTERN = re.compile(r"^[a-z0-9-]{1,64}$")
RESERVED_SLUGS = frozenset({"redeem", "pickup"})
MAX_CONTENT_BYTES = 900 * 1024
MAX_TITLE_LENGTH = 200
MAX_NOTE_LENGTH = 500
DEFAULT_CODE_TTL_MINUTES = 60
MAX_CODE_TTL_MINUTES = 1440
PICKUP_CODE_ALPHABET = "".join(ch for ch in SERVICE_TOKEN_ALPHABET if ch.isupper() or ch.isdigit())
PICKUP_CODE_LENGTH = 12
REDEEM_FAILURE_WINDOW_SECONDS = 600
REDEEM_FAILURE_LIMIT = 10
SEALED_DOCS_CLEANUP_TASK_KEY = "sealed_docs_cleanup"
SEALED_DOCS_CLEANUP_JOB_TYPE = "sealed-docs.cleanup"


class SealedDocError(ValueError):
    pass


class SealedDocNotFound(LookupError):
    pass


class SealedDocTooLarge(SealedDocError):
    pass


@dataclass(frozen=True)
class SealedDocActor:
    kind: str  # "user" | "service"
    user_id: int | None
    service_token_id: str | None = None

    @property
    def label(self) -> str:
        return f"service:{self.service_token_id}" if self.kind == "service" else f"user:{self.user_id}"


def normalize_slug(slug: str) -> str:
    value = (slug or "").strip()
    if not SLUG_PATTERN.fullmatch(value) or value in RESERVED_SLUGS:
        raise SealedDocError("slug 只允许 a-z、0-9 和 -（1-64 位），且不能为保留字")
    return value


def _encrypt_body(content: str) -> str:
    # _encrypt_secret strips whitespace; wrap as JSON to keep the Markdown byte-exact.
    return _encrypt_secret(json.dumps(content, ensure_ascii=False))


def _decrypt_body(value: str) -> str:
    payload = _decrypt_secret(value)
    return json.loads(payload) if payload else ""


def _serialize_doc(doc: SealedDoc) -> dict[str, Any]:
    return {
        "id": doc.id,
        "slug": doc.slug,
        "title": doc.title,
        "owner_user_id": doc.owner_user_id,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


def _get_doc(session: Session, slug: str) -> SealedDoc:
    doc = session.exec(select(SealedDoc).where(SealedDoc.slug == normalize_slug(slug))).first()
    if doc is None:
        raise SealedDocNotFound(slug)
    return doc


def list_docs(session: Session) -> list[dict[str, Any]]:
    docs = session.exec(select(SealedDoc).order_by(SealedDoc.slug)).all()
    return [_serialize_doc(doc) for doc in docs]


def read_doc(session: Session, slug: str) -> dict[str, Any]:
    doc = _get_doc(session, slug)
    return {**_serialize_doc(doc), "content": _decrypt_body(doc.content_encrypted)}


def put_doc(session: Session, slug: str, *, title: str, content: str, actor: SealedDocActor) -> tuple[dict[str, Any], bool]:
    """Create or overwrite; returns (doc, created)."""
    slug = normalize_slug(slug)
    title = (title or "").strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise SealedDocError(f"标题不能超过 {MAX_TITLE_LENGTH} 字")
    if len((content or "").encode("utf-8")) > MAX_CONTENT_BYTES:
        raise SealedDocTooLarge(f"正文不能超过 {MAX_CONTENT_BYTES // 1024}KB")
    now = time.time()
    doc = session.exec(select(SealedDoc).where(SealedDoc.slug == slug)).first()
    created = doc is None
    if doc is None:
        doc = SealedDoc(slug=slug, owner_user_id=actor.user_id, created_at=now)
    doc.title = title or slug
    doc.content_encrypted = _encrypt_body(content or "")
    doc.updated_at = now
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return _serialize_doc(doc), created


def delete_doc(session: Session, slug: str) -> None:
    doc = _get_doc(session, slug)
    _delete_doc_with_codes(session, doc)
    session.commit()


def _delete_doc_with_codes(session: Session, doc: SealedDoc) -> None:
    for code in session.exec(select(SealedDocPickupCode).where(SealedDocPickupCode.doc_id == doc.id)).all():
        session.delete(code)
    session.delete(doc)


def cleanup_inactive_resources(session: Session, *, now: float | None = None) -> dict[str, int]:
    """Delete inactive codes and documents that no longer have a valid pickup code."""
    cutoff = time.time() if now is None else now
    inactive_codes = session.exec(
        select(SealedDocPickupCode).where(
            (SealedDocPickupCode.used_at.is_not(None))
            | (SealedDocPickupCode.revoked_at.is_not(None))
            | (SealedDocPickupCode.expires_at <= cutoff)
        )
    ).all()
    for code in inactive_codes:
        session.delete(code)

    deleted_docs = 0
    for doc in session.exec(select(SealedDoc)).all():
        valid_code = session.exec(
            select(SealedDocPickupCode.id).where(
                SealedDocPickupCode.doc_id == doc.id,
                SealedDocPickupCode.used_at.is_(None),
                SealedDocPickupCode.revoked_at.is_(None),
                SealedDocPickupCode.expires_at > cutoff,
            )
        ).first()
        if valid_code is None:
            _delete_doc_with_codes(session, doc)
            deleted_docs += 1

    session.commit()
    return {"deleted_codes": len(inactive_codes), "deleted_docs": deleted_docs}


def normalize_pickup_code(value: str) -> str:
    return re.sub(r"[\s-]+", "", value or "").upper()


def _hash_pickup_code(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _format_pickup_code(normalized: str) -> str:
    return "-".join(normalized[index:index + 4] for index in range(0, len(normalized), 4))


def _code_status(code: SealedDocPickupCode, now: float) -> str:
    if code.revoked_at is not None:
        return "revoked"
    if code.used_at is not None:
        return "used"
    if code.expires_at <= now:
        return "expired"
    return "unused"


def _serialize_code(code: SealedDocPickupCode, now: float) -> dict[str, Any]:
    return {
        "id": code.id,
        "note": code.note,
        "created_by": code.created_by,
        "created_at": code.created_at,
        "expires_at": code.expires_at,
        "used_at": code.used_at,
        "used_ip": code.used_ip,
        "revoked_at": code.revoked_at,
        "status": _code_status(code, now),
    }


def create_pickup_code(
    session: Session,
    slug: str,
    *,
    ttl_minutes: int = DEFAULT_CODE_TTL_MINUTES,
    note: str = "",
    actor: SealedDocActor,
) -> dict[str, Any]:
    if not 1 <= int(ttl_minutes) <= MAX_CODE_TTL_MINUTES:
        raise SealedDocError(f"有效期须为 1 至 {MAX_CODE_TTL_MINUTES} 分钟")
    note = (note or "").strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise SealedDocError(f"备注不能超过 {MAX_NOTE_LENGTH} 字")
    doc = _get_doc(session, slug)
    normalized = "".join(secrets.choice(PICKUP_CODE_ALPHABET) for _ in range(PICKUP_CODE_LENGTH))
    now = time.time()
    code = SealedDocPickupCode(
        doc_id=doc.id,
        code_hash=_hash_pickup_code(normalized),
        note=note,
        created_by=actor.label,
        created_at=now,
        expires_at=now + int(ttl_minutes) * 60,
    )
    session.add(code)
    session.commit()
    session.refresh(code)
    return {**_serialize_code(code, now), "code": _format_pickup_code(normalized)}


def list_pickup_codes(session: Session, slug: str) -> list[dict[str, Any]]:
    doc = _get_doc(session, slug)
    now = time.time()
    codes = session.exec(
        select(SealedDocPickupCode)
        .where(SealedDocPickupCode.doc_id == doc.id)
        .order_by(SealedDocPickupCode.created_at.desc())
    ).all()
    return [_serialize_code(code, now) for code in codes]


def revoke_pickup_code(session: Session, slug: str, code_id: str) -> dict[str, Any]:
    doc = _get_doc(session, slug)
    code = session.get(SealedDocPickupCode, code_id)
    if code is None or code.doc_id != doc.id:
        raise SealedDocNotFound(code_id)
    now = time.time()
    if code.revoked_at is None:
        code.revoked_at = now
        session.add(code)
    result = _serialize_code(code, now)
    valid_code = session.exec(
        select(SealedDocPickupCode.id).where(
            SealedDocPickupCode.doc_id == doc.id,
            SealedDocPickupCode.id != code.id,
            SealedDocPickupCode.used_at.is_(None),
            SealedDocPickupCode.revoked_at.is_(None),
            SealedDocPickupCode.expires_at > now,
        )
    ).first()
    if valid_code is None:
        _delete_doc_with_codes(session, doc)
    else:
        session.delete(code)
    session.commit()
    return result


def _valid_pickup_code_hash(raw_code: str) -> tuple[str, str] | None:
    normalized = normalize_pickup_code(raw_code)
    if len(normalized) != PICKUP_CODE_LENGTH or any(ch not in PICKUP_CODE_ALPHABET for ch in normalized):
        return None
    return normalized, _hash_pickup_code(normalized)


def peek_pickup_code(session: Session, raw_code: str) -> dict[str, Any] | None:
    """Read-only check for pickup links; never consumes the code (link previews prefetch GETs)."""
    parsed = _valid_pickup_code_hash(raw_code)
    if parsed is None:
        return None
    normalized, code_hash = parsed
    code = session.exec(select(SealedDocPickupCode).where(SealedDocPickupCode.code_hash == code_hash)).first()
    if code is None or _code_status(code, time.time()) != "unused":
        return None
    doc = session.get(SealedDoc, code.doc_id)
    if doc is None:
        return None
    return {"code": _format_pickup_code(normalized), "slug": doc.slug, "title": doc.title, "expires_at": code.expires_at}


def redeem_pickup_code(session: Session, raw_code: str, *, client_ip: str) -> str | None:
    """Atomically consume a code, return its body, and delete consumed resources."""
    parsed = _valid_pickup_code_hash(raw_code)
    if parsed is None:
        return None
    _, code_hash = parsed
    now = time.time()
    # The conditional UPDATE claims the code before the body is read. Keep the
    # transaction open until decryption and cleanup finish so a concurrent
    # redeem cannot delete the document before this request returns it.
    result = session.exec(
        update(SealedDocPickupCode)
        .where(
            SealedDocPickupCode.code_hash == code_hash,
            SealedDocPickupCode.used_at.is_(None),
            SealedDocPickupCode.revoked_at.is_(None),
            SealedDocPickupCode.expires_at > now,
        )
        .values(used_at=now, used_ip=(client_ip or "")[:64])
    )
    if result.rowcount != 1:
        session.rollback()
        return None
    code = session.exec(select(SealedDocPickupCode).where(SealedDocPickupCode.code_hash == code_hash)).first()
    doc = session.get(SealedDoc, code.doc_id) if code else None
    if doc is None:
        if code is not None:
            session.delete(code)
        session.commit()
        return None
    content = _decrypt_body(doc.content_encrypted)

    invalid_codes = session.exec(
        select(SealedDocPickupCode).where(
            SealedDocPickupCode.doc_id == doc.id,
            (SealedDocPickupCode.used_at.is_not(None))
            | (SealedDocPickupCode.revoked_at.is_not(None))
            | (SealedDocPickupCode.expires_at <= now),
        )
    ).all()
    valid_code = session.exec(
        select(SealedDocPickupCode.id).where(
            SealedDocPickupCode.doc_id == doc.id,
            SealedDocPickupCode.used_at.is_(None),
            SealedDocPickupCode.revoked_at.is_(None),
            SealedDocPickupCode.expires_at > now,
        )
    ).first()
    if valid_code is None:
        _delete_doc_with_codes(session, doc)
    else:
        for invalid_code in invalid_codes:
            session.delete(invalid_code)
    session.commit()
    return content


class RedeemFailureLimiter:
    """In-process per-IP failure counter over a sliding window."""

    def __init__(self, *, limit: int = REDEEM_FAILURE_LIMIT, window_seconds: float = REDEEM_FAILURE_WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._failures.setdefault(key, deque())
        while bucket and bucket[0] <= now - self.window_seconds:
            bucket.popleft()
        if not bucket:
            self._failures.pop(key, None)
        return bucket

    def is_blocked(self, key: str, now: float | None = None) -> bool:
        with self._lock:
            return len(self._prune(key, now or time.time())) >= self.limit

    def record_failure(self, key: str, now: float | None = None) -> None:
        now = now or time.time()
        with self._lock:
            self._prune(key, now)
            self._failures.setdefault(key, deque()).append(now)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


redeem_failure_limiter = RedeemFailureLimiter()
