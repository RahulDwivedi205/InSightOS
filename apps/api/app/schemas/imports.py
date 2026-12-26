from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ImportFileSpec(BaseModel):
    kind: str = Field(pattern="^(orders|order_items|products|refunds)$")
    filename: str


class ImportCreate(BaseModel):
    mode: str = Field(default="upsert", pattern="^(upsert|replace)$")
    files: list[ImportFileSpec] = Field(min_length=1)
    schema_version: str = "1.0"
    mapping: dict[str, Any] = Field(default_factory=dict)


class ImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    store_id: UUID
    status: str
    data_version: int
    counts: dict[str, Any]
    mapping: dict[str, Any]
    created_at: datetime
