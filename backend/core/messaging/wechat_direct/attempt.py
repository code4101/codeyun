"""One admitted task attempt, from original preparation through model completion.

Owner cancellation belongs to the task, not only to the model subprocess.
The same token owns attachment requests; a replacement task gets a new token
and can retry originals without reviving cancelled work.
"""
from dataclasses import dataclass, field
import threading
import uuid


@dataclass
class TaskAttempt:
    identity: tuple
    chat: dict
    through: int
    private: bool
    manual_local_id: int | None = None
    retry_of: int | None = None
    token: str = field(default_factory=lambda: uuid.uuid4().hex)
    stop: threading.Event = field(default_factory=threading.Event)
    messages: list[dict] = field(default_factory=list)
    request_seqs: list[int] = field(default_factory=list)
    phase: str = 'preparing'
    owner_cancelled: bool = False
    turn_id: int | None = None
    resources_closed: bool = False
    pending_messages: list[dict] = field(default_factory=list)
    pending_request_seqs: list[int] = field(default_factory=list)
    pending_through: int = 0

    def tag(self, messages: list[dict]) -> list[dict]:
        return [{**message, '_attachment_request_id': self.token} for message in messages]
