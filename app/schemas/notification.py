from datetime import datetime

from pydantic import BaseModel


class NotificationRead(BaseModel):
    id: int
    title: str
    body: str
    category: str | None = None
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationSend(BaseModel):
    audience: str = "all"  # 'all' or a user email
    title: str
    body: str
    category: str | None = None
