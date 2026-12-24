from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class GuestAuthOut(CamelModel):
    customer_id: str
    token: str
    token_type: str = "Bearer"
    expires_at: str = Field(description="UTC ISO 时间戳")


class CustomerOut(CamelModel):
    customer_id: str
    kind: str
    nickname: str | None = None
    phone: str | None = None
    created_at: str
