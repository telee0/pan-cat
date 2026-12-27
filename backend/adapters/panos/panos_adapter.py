from __future__ import annotations

from typing import Any

from backend.adapters.base_adapter import BaseDeviceAdapter
from backend.adapters.panos.panos_login import PanosLogin
from backend.adapters.panos.panos_navigation import PanosNavigation
from backend.models.device import Device
from backend.models.responses import ValidationError
from backend.models.session import NavigationRequest


class PanosAdapter(BaseDeviceAdapter):
    vendor = "paloalto"
    family = "panos"

    def __init__(self) -> None:
        self.login_helper = PanosLogin()
        self.nav_helper = PanosNavigation()

    async def connect(self, session: Any, device: Device) -> None:
        base_url = self.login_helper.build_base_url(
            device.management_address,
            device.management_port,
        )
        session.info.base_url = base_url
        timeout_ms = session.profile.get("timeouts", {}).get("connect_ms", 15_000)
        await self.login_helper.open_login_page(session, timeout_ms=timeout_ms)

    async def authenticate(self, session: Any, credentials: dict[str, str]) -> bool:
        timeout_ms = session.profile.get("timeouts", {}).get("login_ms", 20_000)
        return await self.login_helper.submit_credentials(session, credentials, timeout_ms=timeout_ms)

    async def is_session_expired(self, session: Any) -> bool:
        page = session.lease.page
        current_url = page.url or ""
        if not self.login_helper.is_same_origin(current_url, session.info.base_url):
            return True
        if await self.login_helper.detect_authenticated(session):
            return False
        has_password_field = await page.locator("input[type='password']").count() > 0
        return has_password_field

    async def navigate(self, session: Any, request: NavigationRequest) -> str:
        url = await self.nav_helper.navigate_to(session, request)
        if not self.login_helper.is_same_origin(url, session.info.base_url):
            raise ValidationError(
                "Navigation left the expected PAN-OS device origin.",
                context={"url": url, "expected_origin": session.info.base_url},
            )
        return url

    async def inspect(self, session: Any, target: dict[str, Any]) -> dict[str, Any]:
        # Phase 4 implements DOM inspection and locator candidate generation.
        page = session.lease.page
        return {"url": page.url, "target": target}

    async def capture(self, session: Any, target: dict[str, Any]) -> bytes:
        # Phase 5 implements element/region/full-page screenshot capture.
        page = session.lease.page
        return await page.screenshot(full_page=False)

    async def disconnect(self, session: Any) -> None:
        # Context/browser teardown is owned by SessionManager/BrowserManager.
        return None