"""Access request and response contracts."""
from typing import Optional, List, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field


class Token(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    access_token: str
    token_type: str
    refresh_token: Optional[str] = None

class TokenRefresh(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    refresh_token: str

class UserCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    username: str
    nickname: Optional[str] = None
    phone: Optional[str] = None
    password: str
    email: Optional[str] = None
    is_active: bool = True

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    nickname: str
    avatar_url: Optional[str] = None
    password_needs_reset: Optional[bool] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    is_active: bool
    is_superuser: bool


class AccountUserOption(BaseModel):
    id: int
    username: str
    nickname: str = ""


class AccountUserOptionsResponse(BaseModel):
    users: List[AccountUserOption]


class AdminAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    nickname: str
    admin_note: str
    email: Optional[str] = None
    phone: Optional[str] = None
    password_plain: str
    is_active: bool
    is_superuser: bool
    created_at: float

class UserLogin(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    username: str
    password: str

