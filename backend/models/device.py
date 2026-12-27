from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class DeviceStatus(str, Enum):
    UNKNOWN = "unknown"
    ONLINE = "online"
    UNREACHABLE = "unreachable"
    DISABLED = "disabled"


class DeviceBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    vendor: str = Field(default="paloalto", min_length=1, max_length=64)
    family: str = Field(default="panos", min_length=1, max_length=64)
    model: str | None = Field(default=None, max_length=64)
    management_address: str = Field(..., min_length=1, max_length=255)
    management_port: int = Field(default=443, ge=1, le=65535)
    software_version: str | None = Field(default=None, max_length=64)
    profile_id: str = Field(default="panos-webui", min_length=1, max_length=64)
    credential_ref: str = Field(..., min_length=1, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class DeviceCreate(DeviceBase):
    device_id: str = Field(..., min_length=1, max_length=64)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    vendor: str | None = Field(default=None, min_length=1, max_length=64)
    family: str | None = Field(default=None, min_length=1, max_length=64)
    model: str | None = Field(default=None, max_length=64)
    management_address: str | None = Field(default=None, min_length=1, max_length=255)
    management_port: int | None = Field(default=None, ge=1, le=65535)
    software_version: str | None = Field(default=None, max_length=64)
    profile_id: str | None = Field(default=None, min_length=1, max_length=64)
    credential_ref: str | None = Field(default=None, min_length=1, max_length=128)
    metadata: dict[str, Any] | None = None
    enabled: bool | None = None


class Device(DeviceBase):
    device_id: str
    status: DeviceStatus = DeviceStatus.UNKNOWN
    last_checked_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConnectivityTestResult(BaseModel):
    device_id: str
    reachable: bool
    status: DeviceStatus
    latency_ms: float | None = None
    credential_ref_present: bool
    message: str
    checked_at: datetime