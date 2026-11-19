"""Device JSON transport shared by HTTP adapters and application workers.

The caller owns authorization and timeout choice. Preserve the existing protocol:
release the entry's ORM session before network I/O, bypass ambient proxies, and
return unsuccessful/non-JSON responses for the caller's error handling. Streaming
response adaptation remains in HTTP. No retry, background worker or state owner.
"""
from typing import Any, Dict, List, Optional
import requests
from fastapi import HTTPException
from sqlalchemy.orm import object_session
from backend.models import UserDevice

REMOTE_DEVICE_DIRECT_PROXIES = {"http": "", "https": "", "all": "", "no_proxy": "*"}


def remote_base_url(entry: UserDevice) -> str:
    if entry.mode != "remote":
        raise HTTPException(status_code=400, detail="This entry is not a remote entry")
    if not entry.server_url:
        raise HTTPException(status_code=400, detail="Remote entry has no server_url configured")
    return entry.server_url.rstrip("/")



def proxy_headers(entry: UserDevice) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {entry.token}",
        "X-Device-Token": entry.token,
    }



def release_entry_session(entry: UserDevice) -> None:
    session = object_session(entry)
    if session is not None:
        session.expunge(entry)
        session.close()



def fetch_remote_json(
    entry: UserDevice,
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Any] = None,
    timeout: int | float | None = 10,
) -> tuple[Dict[str, Any] | List[Any], requests.Response | None]:
    target_url = f"{remote_base_url(entry)}/api{path}"
    headers = proxy_headers(entry)
    release_entry_session(entry)
    try:
        resp = requests.request(
            method=method,
            url=target_url,
            headers=headers,
            params=params,
            json=json_body,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach remote device: {exc}") from exc

    if resp.status_code >= 400:
        return {}, resp

    content_type = resp.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        return {}, resp

    return resp.json(), None



def extract_remote_json_detail(resp: requests.Response) -> str:
    detail = None
    try:
        payload = resp.json()
    except ValueError:
        payload = None

    if isinstance(payload, dict):
        raw_detail = payload.get("detail") or payload.get("message") or payload.get("error")
        if isinstance(raw_detail, str) and raw_detail.strip():
            detail = raw_detail.strip()

    if not detail:
        detail = resp.text.strip() or f"Remote request failed with HTTP {resp.status_code}"

    return detail



def raise_remote_json_error(resp: requests.Response) -> None:
    detail = extract_remote_json_detail(resp)
    raise HTTPException(status_code=resp.status_code, detail=detail)


def request_remote_json_direct(
    base_url: str,
    headers: dict[str, str],
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    timeout: int | float | None = 30,
) -> tuple[dict[str, Any], requests.Response | None]:
    try:
        resp = requests.request(
            method=method,
            url=f"{base_url}/api{path}",
            headers=headers,
            params=params,
            json=json_body,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach remote device: {exc}") from exc

    if resp.status_code >= 400:
        return {}, resp

    content_type = resp.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        raise HTTPException(status_code=502, detail="Remote device returned a non-JSON task response")
    payload = resp.json()
    return payload if isinstance(payload, dict) else {}, None
