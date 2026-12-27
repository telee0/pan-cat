from __future__ import annotations

from typing import Any

from backend.models.responses import ValidationError
from backend.models.session import NavigationRequest


class PanosNavigation:
    """Resolves and executes PAN-OS Web UI navigation while guarding device origin."""

    @staticmethod
    def resolve_url(session: Any, request: NavigationRequest) -> str:
        base_url: str = session.info.base_url
        nav_map: dict[str, str] = session.profile.get("navigation_map", {})

        if request.route_key:
            fragment = nav_map.get(request.route_key)
            if not fragment:
                raise ValidationError(
                    f"Unknown PAN-OS navigation route '{request.route_key}'.",
                    context={"route_key": request.route_key},
                )
            landing_path = session.profile.get("landing_path", "/php/frameset.php")
            return f"{base_url}{landing_path}{fragment}"

        if request.url_path:
            if not request.url_path.startswith("/"):
                raise ValidationError(
                    "Navigation url_path must start with '/'.",
                    context={"url_path": request.url_path},
                )
            return f"{base_url}{request.url_path}"

        raise ValidationError("NavigationRequest requires either route_key or url_path.")

    async def navigate_to(self, session: Any, request: NavigationRequest) -> str:
        target_url = self.resolve_url(session, request)
        timeout_ms = request.timeout_ms or session.profile.get("timeouts", {}).get(
            "navigation_ms", 20_000
        )
        page = session.lease.page
        await page.goto(target_url, wait_until=request.wait_until, timeout=timeout_ms)
        return page.url