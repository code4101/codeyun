"""Read-through encoding for one exact card generation on the local gateway."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from sqlalchemy import Text, cast
from sqlmodel import Session, select

from backend.core.services.gateway_snapshots import uses_safe_json_numbers
from backend.models import PokemonTcgCardRecord

SNAPSHOT_MAX_BYTES = 4 * 1024 * 1024


def card_search_text(card: dict[str, Any]) -> str:
    text = " ".join(
        str(card.get(key) or "") for key in (
            "official_name", "display_title", "pokemon_species", "set_name",
            "official_id", "attacks_text", "flavor_text",
        )
    ).lower()
    zh = card.get("zh") if isinstance(card.get("zh"), dict) else {}
    return f"{text} " + " ".join(str(value or "") for value in zh.values()).lower()


def card_type_key(card: dict[str, Any]) -> str:
    return str(card.get("color") or "")


def card_sort_key(card: dict[str, Any]) -> tuple[str, int, str]:
    number = card.get("official_number")
    return (
        str(card.get("set_slug") or ""),
        int(number) if str(number or "").isdigit() else 999,
        str(card.get("source_card_slug") or ""),
    )


def _serialize_rows(cards: list[dict[str, Any]]) -> bytes | None:
    try:
        rows = [{
            "card": card, "type_key": card_type_key(card),
            "search_text": card_search_text(card), "sort_key": list(card_sort_key(card)),
        } for card in cards]
        if not uses_safe_json_numbers(rows):
            return None
        encoded = json.dumps(rows, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        return encoded if len(encoded) < SNAPSHOT_MAX_BYTES else None
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=1)
def _encode_generation(database: tuple[tuple[str | None, str | None], ...], file: bytes) -> bytes | None:
    if not database:
        data = json.loads(file.decode("utf-8"))
        if not isinstance(data, list):
            return None
        return _serialize_rows([card for card in data if isinstance(card, dict)])
    cards = []
    for raw, translation in database:
        card = dict((json.loads(raw) if raw is not None else None) or {})
        card["zh"] = dict((json.loads(translation) if translation is not None else None) or {})
        card["_storage"] = "database"
        cards.append(card)
    return _serialize_rows(cards)


def read_encoded_card_rows(session: Session, dataset_id: str, fallback: Path) -> bytes | None:
    """Check actual stored bytes on every read and only re-encode when they change."""
    record = PokemonTcgCardRecord
    result = session.exec(
        select(cast(record.raw_json, Text), cast(record.zh_json, Text)).where(record.dataset_id == dataset_id)
    )
    database = tuple((raw, translation) for raw, translation in result)
    file = b""
    try:
        if database:
            input_bytes = sum(len(value.encode("utf-8")) for pair in database for value in pair if value is not None)
            if input_bytes > SNAPSHOT_MAX_BYTES:
                return None
        else:
            try:
                with fallback.open("rb") as stream:
                    file = stream.read(SNAPSHOT_MAX_BYTES + 1)
            except FileNotFoundError:
                file = b"[]"
            if len(file) > SNAPSHOT_MAX_BYTES:
                return None
        return _encode_generation(database, file)
    except (OSError, TypeError, ValueError):
        return None
