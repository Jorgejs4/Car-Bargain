"""Schemas de los avisos al móvil."""

from pydantic import BaseModel, Field


class PushKeyRead(BaseModel):
    public_key: str


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_\-+/=]+$")
    auth: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-+/=]+$")


class PushSubscriptionCreate(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2000)
    keys: PushKeys


class PushSubscriptionDelete(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2000)
