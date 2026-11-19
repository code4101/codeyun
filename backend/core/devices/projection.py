"""Public device-entry projection shared by device and attendance applications.

This view does not fetch tokens, query storage, mutate entries or manage access.
Callers select authorized entries. Local server addresses remain hidden and
credential fields remain unset under the existing response schema.
"""
from typing import Optional

from backend.models import UserDevice
from backend.schemas import DeviceRead, UserDeviceRead


def _entry_type(user_device: UserDevice) -> str:
    return "LocalDevice" if user_device.mode == "local" else "RemoteDevice"


def _client_visible_server_url(user_device: UserDevice) -> Optional[str]:
    if user_device.mode == "local":
        return None
    return user_device.server_url


def _device_read(user_device: UserDevice) -> DeviceRead:
    return DeviceRead(
        id=user_device.device_id,
        name=user_device.name,
        type=_entry_type(user_device),
        server_url=_client_visible_server_url(user_device),
        order_index=user_device.order_index,
        created_at=user_device.created_at,
        updated_at=user_device.updated_at,
    )


def read_device_entry(user_device: UserDevice) -> UserDeviceRead:
    """Project an already-authorized entry without exposing its token or local URL."""
    return UserDeviceRead(
        id=user_device.entry_id,
        user_id=user_device.user_id,
        device_id=user_device.device_id,
        mode=user_device.mode,
        alias=user_device.name,
        name=user_device.name,
        server_url=_client_visible_server_url(user_device),
        is_active=user_device.is_active,
        created_at=user_device.created_at,
        updated_at=user_device.updated_at,
        device=_device_read(user_device),
    )

