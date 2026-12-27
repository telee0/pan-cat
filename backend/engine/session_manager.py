from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from backend.engine.browser_manager import BrowserLease, BrowserManager
from backend.models.responses import NotFoundError
from backend.models.session import BrowserLaunchOptions, SessionInfo, SessionState
from backend.utils.identifiers import new_id
from backend.utils.logging import get_logger


@dataclass
class ManagedSession:
    info: SessionInfo
    lease: BrowserLease | None = None
    profile: dict[str, Any] = field(default_factory=dict)
    adapter: Any = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class SessionManager:
    """Tracks active browser sessions and enforces clean teardown."""

    def __init__(self, browser_manager: BrowserManager) -> None:
        self.browser_manager = browser_manager
        self._sessions: dict[str, ManagedSession] = {}
        self._logger = get_logger("session_manager")

    def list_sessions(self) -> list[SessionInfo]:
        return [s.info for s in self._sessions.values()]

    def get_session(self, session_id: str) -> ManagedSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError(
                f"Browser session '{session_id}' not found.",
                context={"session_id": session_id},
            )
        return session

    async def create_session(
        self,
        *,
        device_id: str,
        profile_id: str,
        vendor: str,
        family: str,
        base_url: str,
        options: BrowserLaunchOptions,
        profile: dict[str, Any],
    ) -> ManagedSession:
        session_id = new_id("SES")
        now = datetime.now(timezone.utc)
        info = SessionInfo(
            session_id=session_id,
            device_id=device_id,
            profile_id=profile_id,
            vendor=vendor,
            family=family,
            base_url=base_url,
            state=SessionState.CREATED,
            ignore_https_errors=options.ignore_https_errors,
            created_at=now,
            updated_at=now,
        )
        lease = await self.browser_manager.open_lease(options)
        managed = ManagedSession(info=info, lease=lease, profile=profile)
        self._sessions[session_id] = managed
        self._logger.info(
            "Session created",
            extra={"context": {"session_id": session_id, "device_id": device_id}},
        )
        return managed

    def update_state(
        self,
        session_id: str,
        state: SessionState,
        *,
        current_url: str | None = None,
        authenticated: bool | None = None,
        error: str | None = None,
    ) -> SessionInfo:
        managed = self.get_session(session_id)
        managed.info.state = state
        managed.info.updated_at = datetime.now(timezone.utc)
        if current_url is not None:
            managed.info.current_url = current_url
        if authenticated is not None:
            managed.info.authenticated = authenticated
        managed.info.last_error = error
        return managed.info

    async def close_session(self, session_id: str) -> SessionInfo:
        managed = self.get_session(session_id)
        async with managed.lock:
            if managed.adapter is not None and managed.lease is not None:
                try:
                    await managed.adapter.disconnect(managed)
                except Exception:
                    pass
            if managed.lease is not None:
                await self.browser_manager.close_lease(managed.lease)
                managed.lease = None
            managed.info.state = SessionState.DISCONNECTED
            managed.info.authenticated = False
            managed.info.updated_at = datetime.now(timezone.utc)
        self._sessions.pop(session_id, None)
        return managed.info

    async def close_all(self) -> None:
        for session_id in list(self._sessions.keys()):
            try:
                await self.close_session(session_id)
            except Exception:
                pass