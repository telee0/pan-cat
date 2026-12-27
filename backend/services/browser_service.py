from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.async_api import Page

from backend.adapters.base_adapter import BaseDeviceAdapter
from backend.adapters.panos.panos_adapter import PanosAdapter
from backend.engine.browser_manager import BrowserManager
from backend.engine.session_manager import SessionManager
from backend.models.device import Device
from backend.models.responses import NotFoundError, ValidationError
from backend.models.session import (
    BrowserLaunchOptions,
    LoginTestResult,
    NavigationRequest,
    SessionInfo,
    SessionState,
)
from backend.services.config_service import ConfigService
from backend.services.device_service import DeviceService
from backend.storage.json_store import JsonStore


class BrowserService:
    def __init__(
        self,
        root_dir: Path | None = None,
        *,
        device_service: DeviceService | None = None,
        config_service: ConfigService | None = None,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        self.root_dir = (root_dir or Path(".")).resolve()
        self.config_service = config_service or ConfigService(self.root_dir)
        self.device_service = device_service or DeviceService(self.root_dir)
        self.json_store = JsonStore(self.root_dir)

        cfg = self.config_service.load_application_config()
        self.browser_manager = browser_manager or BrowserManager(
            max_sessions=cfg.runtime.max_browser_sessions
        )
        self.session_manager = SessionManager(self.browser_manager)

    def _default_executable_path(self) -> str | None:
        raw_cfg = self.json_store.read_json(ConfigService.CONFIG_REL_PATH, default={})
        if isinstance(raw_cfg, dict):
            runtime = raw_cfg.get("runtime")
            if isinstance(runtime, dict):
                path = runtime.get("browser_executable_path")
                if isinstance(path, str) and path.strip():
                    return path.strip()
        return None

    def load_profile(self, profile_id: str) -> dict[str, Any]:
        clean_id = profile_id.strip()
        profile_path = Path("config/profiles") / f"{clean_id}.json"
        data = self.json_store.read_json(profile_path, default=None)
        if not isinstance(data, dict):
            raise ValidationError(
                f"Device profile '{profile_id}' not found.",
                context={"profile_id": profile_id},
            )
        return data

    def build_adapter(self, device: Device) -> BaseDeviceAdapter:
        if device.vendor == "paloalto" and device.family == "panos":
            return PanosAdapter()
        raise ValidationError(
            f"No adapter registered for vendor='{device.vendor}' family='{device.family}'.",
            context={"device_id": device.device_id},
        )

    def list_sessions(self) -> list[SessionInfo]:
        return self.session_manager.list_sessions()

    async def get_session_page(self, session_id: str) -> Page:
        """Return the active Playwright Page for an existing managed session."""
        managed = self.session_manager.get_session(session_id)
        lease = getattr(managed, "lease", None)
        if lease is None:
            raise NotFoundError(
                f"Session '{session_id}' has no active browser lease.",
                context={"session_id": session_id},
            )

        page: Page | None = getattr(lease, "page", None)
        if page is not None and not page.is_closed():
            return page

        context = getattr(lease, "context", None)
        if context is not None:
            pages = [p for p in context.pages if not p.is_closed()]
            if pages:
                lease.page = pages[-1]
                return lease.page

            lease.page = await context.new_page()
            return lease.page

        raise ValidationError(
            f"Session '{session_id}' has no usable Playwright page or context.",
            context={"session_id": session_id},
        )

    async def test_login(
        self,
        device_id: str,
        options: BrowserLaunchOptions | None = None,
    ) -> LoginTestResult:
        device = self.device_service.get_device(device_id)
        if not device.enabled:
            raise ValidationError(
                f"Device '{device_id}' is disabled.",
                context={"device_id": device_id},
            )

        launch_opts = (options or BrowserLaunchOptions()).model_copy(deep=True)
        if not launch_opts.executable_path:
            launch_opts.executable_path = self._default_executable_path()

        profile = self.load_profile(device.profile_id)
        adapter = self.build_adapter(device)
        credentials = self.device_service.credential_manager.resolve(device.credential_ref)
        base_url = f"https://{device.management_address}:{device.management_port}"

        managed = await self.session_manager.create_session(
            device_id=device.device_id,
            profile_id=device.profile_id,
            vendor=device.vendor,
            family=device.family,
            base_url=base_url,
            options=launch_opts,
            profile=profile,
        )
        managed.adapter = adapter
        session_id = managed.info.session_id
        authenticated = False

        try:
            self.session_manager.update_state(session_id, SessionState.CONNECTING)
            await adapter.connect(managed, device)
            authenticated = await adapter.authenticate(managed, credentials)
            current_url = managed.lease.page.url if managed.lease else None

            if authenticated:
                self.session_manager.update_state(
                    session_id,
                    SessionState.AUTHENTICATED,
                    current_url=current_url,
                    authenticated=True,
                )
                return LoginTestResult(
                    device_id=device.device_id,
                    session_id=session_id,
                    authenticated=True,
                    current_url=current_url,
                    message="Authenticated to PAN-OS Web UI.",
                )

            error_msg = "Authentication failed or login confirmation markers were not detected."
            self.session_manager.update_state(
                session_id,
                SessionState.FAILED,
                current_url=current_url,
                authenticated=False,
                error=error_msg,
            )
            return LoginTestResult(
                device_id=device.device_id,
                session_id=session_id,
                authenticated=False,
                current_url=current_url,
                message=error_msg,
            )
        except Exception as exc:
            self.session_manager.update_state(
                session_id,
                SessionState.FAILED,
                authenticated=False,
                error=str(exc),
            )
            return LoginTestResult(
                device_id=device.device_id,
                session_id=session_id,
                authenticated=False,
                message=f"Login test failed: {exc}",
            )
        finally:
            if not (launch_opts.keep_open and authenticated):
                await self.session_manager.close_session(session_id)

    async def navigate_session(self, session_id: str, request: NavigationRequest) -> SessionInfo:
        managed = self.session_manager.get_session(session_id)
        if managed.adapter is None:
            raise ValidationError("Session has no attached device adapter.")
        url = await managed.adapter.navigate(managed, request)
        return self.session_manager.update_state(
            session_id,
            managed.info.state,
            current_url=url,
        )

    async def close_session(self, session_id: str) -> SessionInfo:
        return await self.session_manager.close_session(session_id)

    async def shutdown(self) -> None:
        await self.session_manager.close_all()