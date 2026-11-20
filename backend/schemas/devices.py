"""Devices request and response contracts."""
from typing import Optional, List, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field

# Device Schemas
class DeviceBase(BaseModel):
    name: str
    type: str = "RemoteDevice"
    server_url: Optional[str] = None
    api_token: Optional[str] = None # Only for admin/local use
    order_index: int = 0

class DeviceCreate(DeviceBase):
    pass

class DeviceRead(DeviceBase):
    id: str
    created_at: float
    updated_at: float

class DeviceUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: Optional[str] = None
    server_url: Optional[str] = None
    api_token: Optional[str] = None
    order_index: Optional[int] = None

# UserDevice Schemas
class UserDeviceBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: int
    device_id: str
    mode: Literal["local", "remote"]
    alias: Optional[str] = None
    name: Optional[str] = None
    server_url: Optional[str] = None
    is_active: bool = True
    
class UserDeviceCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    mode: Literal["local", "remote"]
    device_id: Optional[str] = None
    token: str
    alias: Optional[str] = None
    name: Optional[str] = None
    server_url: Optional[str] = None

class UserDeviceRead(UserDeviceBase):
    created_at: float
    updated_at: float
    device: Optional[DeviceRead] = None

class UserDeviceTokenRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    token: str

class UserDeviceUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    token: Optional[str] = None
    alias: Optional[str] = None
    is_active: Optional[bool] = None
    name: Optional[str] = None
    server_url: Optional[str] = None

