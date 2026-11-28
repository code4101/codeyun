"""Contracts for authorized measurements sent to the loopback Node.js gateway."""

from typing import Any

from fastapi import Request


def accepts_local_gateway_snapshot(request: Request, media_type: str) -> bool:
    return (
        request.headers.get("accept") == media_type
        and request.client is not None
        and request.client.host == "127.0.0.1"
        and request.url.hostname == "127.0.0.1"
        and "x-forwarded-for" not in request.headers
        and "x-forwarded-proto" not in request.headers
    )


def uses_safe_json_numbers(value: Any) -> bool:
    if isinstance(value, (int, float)):
        return abs(value) <= 2**53 - 1
    if isinstance(value, dict):
        return all(uses_safe_json_numbers(item) for item in value.values())
    if isinstance(value, list):
        return all(uses_safe_json_numbers(item) for item in value)
    return True
