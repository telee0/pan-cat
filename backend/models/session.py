from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class SessionState(str, Enum):
    CREATED = "created"
    CONNECTING = "connecting"
    AUTHENTICATED = "authenticated"
    DISCONNECTED = "disconnected"
    FAILED = "failed"


class BrowserLaunchOptions(BaseModel):
    headless: bool = True
    ignore_https_errors: bool = True
    keep_open: bool = False
    executable_path: str | None = Field(default=None, max_length=512)
    viewport_width: int = Field(default=1440, ge=640, le=3840)
    viewport_height: int = Field(default=900, ge=480, le=2160)
    connect_timeout_ms: int = Field(default=15_000, ge=1_000, le=120_000)
    login_timeout_ms: int = Field(default=20_000, ge=1_000, le=180_000)
    navigation_timeout_ms: int = Field(default=20_000, ge=1_000, le=180_000)


class NavigationRequest(BaseModel):
    route_key: str | None = None
    url_path: str | None = None
    wait_until: str = "domcontentloaded"
    timeout_ms: int | None = None


class SessionInfo(BaseModel):
    session_id: str
    device_id: str
    profile_id: str
    vendor: str
    family: str
    base_url: str
    state: SessionState
    current_url: str | None = None
    authenticated: bool = False
    ignore_https_errors: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_error: str | None = None


class LoginTestResult(BaseModel):
    device_id: str
    session_id: str
    authenticated: bool
    current_url: str | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)