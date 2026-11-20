"""Common request and response contracts."""
from typing import Optional, List, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field

PublicResourceId = int | str

