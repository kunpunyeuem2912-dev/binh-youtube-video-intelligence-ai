"""Schema dùng chung."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class DataModeHeader(BaseModel):
    data_mode: str = Field(default="live", description="live hoặc mock")


class HealthResponse(BaseModel):
    status: str
    version: str
    env: str


class ReadyResponse(BaseModel):
    status: str
    database: str
    database_detail: str | None = None
    migrations: str | None = None
    storage: str = "ok"
    storage_detail: str | None = None
    maintenance: bool = False
    maintenance_detail: str | None = None


class LimitsResponse(BaseModel):
    plan: str
    limits: dict[str, Any]
    usage: dict[str, Any]
    features: dict[str, bool]
    data_modes_available: list[str]


class TenantSummary(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    role: str


class AuditEvent(BaseModel):
    action: str
    resource_type: str | None = None
    resource_id: uuid.UUID | None = None
    created_at: datetime | None = None
