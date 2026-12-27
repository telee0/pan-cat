from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlparse

from backend.models.responses import ValidationError
from backend.utils.logging import get_logger


class PanosLogin:
    """Handles PAN-OS Web UI form authentication and login state detection."""

    def __init__(self) -> None:
        self._logger = get_logger("authentication")

    @staticmethod
    def build_base_url(host: str, port: int) -> str:
        clean_host = host.strip()
        if not clean_host or any(ch in clean_host for ch in ("/", "?", "#", "@", " ")):
            raise ValidationError("Invalid management host.", context={"host": host})
        return f"https://{clean_host}:{port}"

    @staticmethod
    def is_same_origin(url: str, base_url: str) -> bool:
        target = urlparse(url)
        expected = urlparse(base_url)
        if not target.scheme or not target.netloc:
            return True
        return target.scheme == expected.scheme and target.netloc == expected.netloc

    async def open_login_page(self, session: Any, timeout_ms: int) -> str:
        page = session.lease.page
        landing_path = session.profile.get("landing_path", "/php/frameset.php")
        target_url = f"{session.info.base_url}{landing_path}"
        await page.goto(target_url, wait_until="domcontentloaded", timeout=timeout_ms)
        return page.url

    async def detect_authenticated(self, session: Any, timeout_ms: int = 8_000) -> bool:
        page = session.lease.page
        markers = session.profile.get("selectors", {}).get("authenticated_markers", [])
        deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000.0)

        while True:
            for selector in markers:
                try:
                    if await page.locator(selector).count() > 0:
                        return True
                except Exception:
                    continue

            current_url = (page.url or "").lower()
            if current_url and "/php/login.php" not in current_url and current_url.startswith("http"):
                return True

            if asyncio.get_running_loop().time() >= deadline:
                return False

            await page.wait_for_timeout(400)

    async def read_login_error(self, session: Any) -> str | None:
        page = session.lease.page
        markers = session.profile.get("selectors", {}).get("login_error_markers", [])
        for selector in markers:
            try:
                loc = page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible():
                    text = (await loc.inner_text()).strip()
                    if text:
                        return text
            except Exception:
                continue
        return None

    async def submit_credentials(
        self,
        session: Any,
        credentials: dict[str, str],
        timeout_ms: int,
    ) -> bool:
        username = credentials.get("username", "").strip()
        secret = credentials.get("secret", "")
        if not username or not secret:
            raise ValidationError(
                "PAN-OS Web UI login requires both username and password/secret in credential ref."
            )

        page = session.lease.page
        selectors = session.profile.get("selectors", {})
        user_sel = selectors.get("username", "input[name='user']")
        pass_sel = selectors.get("password", "input[name='passwd']")
        submit_sel = selectors.get("submit", "button[type='submit'], input[type='submit']")

        user_locator = page.locator(user_sel).locator("visible=true").first
        pass_locator = page.locator(pass_sel).locator("visible=true").first
        submit_locator = page.locator(submit_sel).locator("visible=true").first

        await user_locator.fill(username, timeout=timeout_ms)
        await pass_locator.fill(secret, timeout=timeout_ms)

        await page.evaluate(
            """() => {
                for (const id of ["user", "passwd"]) {
                    const el = document.getElementById(id);
                    if (!el) continue;
                    el.dispatchEvent(new Event("input", { bubbles: true }));
                    el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true }));
                    el.dispatchEvent(new Event("change", { bubbles: true }));
                }
                if (typeof checkSubmitBtnAvail === "function") {
                    checkSubmitBtnAvail();
                }
            }"""
        )

        # Best-effort wait for legacy #submit enablement; do not stall if absent or renamed.
        try:
            await page.wait_for_function(
                """() => {
                    const el = document.getElementById("submit");
                    return !el || !el.disabled;
                }""",
                timeout=min(timeout_ms, 3_000),
            )
        except Exception:
            pass

        click_timeout = min(timeout_ms, 10_000)
        try:
            await submit_locator.click(timeout=click_timeout)
        except Exception:
            await pass_locator.press("Enter", timeout=click_timeout)

        try:
            await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 5_000))
        except Exception:
            pass

        if await self.detect_authenticated(session):
            self._logger.info(
                "PAN-OS Web UI login succeeded",
                extra={"context": {"device_id": session.info.device_id}},
            )
            return True

        error_text = await self.read_login_error(session)
        self._logger.warning(
            "PAN-OS Web UI login did not reach authenticated state",
            extra={"context": {"device_id": session.info.device_id, "reason": error_text}},
        )
        return False