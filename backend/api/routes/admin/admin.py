import os
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.core.access.auth import get_current_active_superuser
from backend.core.devices.device import get_device_id
from backend.core.settings import get_settings


settings = get_settings()

def _create_admin_router() -> APIRouter:
    return APIRouter(
        tags=["admin"],
        dependencies=[Depends(get_current_active_superuser)],
        responses={404: {"description": "Not found"}},
    )


router = _create_admin_router()
device_control_router = _create_admin_router()

# --- Models ---


class DeviceControlIdentityResponse(BaseModel):
    device_id: str
    device_token_enabled: bool
    data_dir: str


@device_control_router.get("/device-control/identity", response_model=DeviceControlIdentityResponse)
def get_device_control_identity():
    return DeviceControlIdentityResponse(
        device_id=get_device_id(),
        device_token_enabled=bool(settings.device_token),
        data_dir=os.fspath(settings.data_dir),
    )


router.include_router(device_control_router)
