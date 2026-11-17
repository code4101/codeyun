"""Command-service request contracts shared by task and device-entry adapters."""
import socket
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

class CreateTaskRequest(BaseModel):
    name: str
    command: str
    cwd: Optional[str] = None
    description: Optional[str] = None
    device_id: Optional[str] = Field(default_factory=socket.gethostname)
    runtime_kind: Optional[str] = "service"
    schedule: Optional[str] = None
    schedule_policy: Optional[Dict[str, Any]] = None
    next_run_at: Optional[str] = None
    timeout: Optional[int] = None

class UpdateTaskRequest(BaseModel):
    name: Optional[str] = None
    command: Optional[str] = None
    cwd: Optional[str] = None
    description: Optional[str] = None
    device_id: Optional[str] = None
    runtime_kind: Optional[str] = None
    schedule: Optional[str] = None
    schedule_policy: Optional[Dict[str, Any]] = None
    next_run_at: Optional[str] = None
    timeout: Optional[int] = None

