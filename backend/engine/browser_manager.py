from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.models.responses import StorageError
from backend.models.session import BrowserLaunchOptions
from backend.utils.logging import get_logger

try:
    from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
except ImportError:  # pragma: no cover
    Browser = Any  # type: ignore[assignment]
    BrowserContext = Any  # type: ignore[assignment]
    Page = Any  # type: ignore[assignment]
    Playwright = Any  # type: ignore[assignment]
    async_playwright = None  # type: ignore[assignment]


@dataclass
class BrowserLease:
    playwright: Playwright | None
    browser: Browser
    context: BrowserContext
    page: Page
    options: BrowserLaunchOptions


class BrowserManager:
    """Manages backend-controlled Playwright browser lifecycles with bounded concurrency."""

    def __init__(self, max_sessions: int = 2) -> None:
        self.max_sessions = max(1, max_sessions)
        self._semaphore = asyncio.Semaphore(self.max_sessions)
        self._active_leases: set[int] = set()
        self._logger = get_logger("browser_automation")

    @property
    def active_count(self) -> int:
        return len(self._active_leases)

    @staticmethod
    def _resolve_executable_path(executable_path: str | None) -> str | None:
        if not executable_path:
            return None
        candidate = Path(executable_path).expanduser()
        if not candidate.is_file():
            raise StorageError(
                "Configured browser executable_path does not exist.",
                context={"executable_path": str(candidate), "retryable": False},
            )
        return str(candidate.resolve())

    async def open_lease(self, options: BrowserLaunchOptions) -> BrowserLease:
        if async_playwright is None:
            raise StorageError(
                "Playwright is not installed in the backend environment.",
                context={"retryable": False},
            )

        resolved_exec_path = self._resolve_executable_path(options.executable_path)

        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=5.0)
        except asyncio.TimeoutError as exc:
            raise StorageError(
                f"All {self.max_sessions} browser session slots are busy. "
                "Close an idle session or increase runtime.max_browser_sessions.",
                context={"max_sessions": self.max_sessions, "active_sessions": self.active_count, "retryable": True},
            ) from exc
        pw: Playwright | None = None
        browser: Browser | None = None
        try:
            pw = await async_playwright().start()
            launch_kwargs: dict[str, Any] = {"headless": options.headless}
            if resolved_exec_path:
                launch_kwargs["executable_path"] = resolved_exec_path
            browser = await pw.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                viewport={
                    "width": options.viewport_width,
                    "height": options.viewport_height,
                },
                ignore_https_errors=options.ignore_https_errors,
            )
            context.set_default_timeout(options.navigation_timeout_ms)
            page = await context.new_page()

            lease = BrowserLease(
                playwright=pw,
                browser=browser,
                context=context,
                page=page,
                options=options,
            )
            self._active_leases.add(id(lease))
            self._logger.info(
                "Playwright browser session opened",
                extra={
                    "context": {
                        "event": "browser_open",
                        "active_sessions": self.active_count,
                        "ignore_https_errors": options.ignore_https_errors,
                        "executable_path": resolved_exec_path or "playwright-managed",
                    }
                },
            )
            return lease
        except StorageError:
            await self._cleanup_partial(pw, browser)
            self._semaphore.release()
            raise
        except Exception as exc:
            await self._cleanup_partial(pw, browser)
            self._semaphore.release()
            raise StorageError(
                "Failed to launch backend Playwright browser session.",
                context={"error": str(exc), "executable_path": resolved_exec_path},
            ) from exc

    async def close_lease(self, lease: BrowserLease) -> None:
        lease_key = id(lease)
        try:
            await self._cleanup_partial(lease.playwright, lease.browser)
        finally:
            self._active_leases.discard(lease_key)
            self._semaphore.release()
            self._logger.info(
                "Playwright browser session closed",
                extra={"context": {"event": "browser_close", "active_sessions": self.active_count}},
            )

    @staticmethod
    async def _cleanup_partial(pw: Playwright | None, browser: Browser | None) -> None:
        for coro_owner, method in ((browser, "close"), (pw, "stop")):
            if coro_owner is None:
                continue
            try:
                await getattr(coro_owner, method)()
            except Exception:
                pass