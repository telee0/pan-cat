from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.engine.audit_runner import execute_target_group_run
from backend.main import create_app
from backend.models.audit_run import CreateRunRequest, RunStatus, TargetCaptureStatus
from backend.models.discovery import (
    CandidateLocator,
    DiscoveryTarget,
    LocatorStrategy,
    SaveTargetsRequest,
    TargetGroup,
)
from backend.services.audit_run_service import AuditRunService
from backend.services.device_service import DeviceService
from backend.services.discovery_service import DiscoveryService


@dataclass
class _FakeLocator:
    page: "_RunnerFakePage"
    selector: str
    index: int = 0

    @property
    def first(self) -> "_FakeLocator":
        return self

    def nth(self, index: int) -> "_FakeLocator":
        return _FakeLocator(page=self.page, selector=self.selector, index=index)

    async def count(self) -> int:
        if self.selector in self.page.failing_targets or self.selector in self.page.missing_values:
            return 0
        return 1

    async def wait_for(self, state: str = "visible", timeout: int = 15_000) -> None:
        if self.selector in self.page.failing_targets:
            raise RuntimeError(f"Locator timeout waiting for {self.selector}")
        if self.selector in self.page.missing_values:
            raise RuntimeError(f"Locator not found: {self.selector}")

    async def scroll_into_view_if_needed(self, timeout: int = 3_000) -> None:
        return None

    async def screenshot(
        self,
        path: str | Path | None = None,
        full_page: bool = False,
        **kwargs: Any,
    ) -> bytes:
        payload = (
            f"PNG-FULL:{self.page.current_url}:{full_page}".encode("utf-8")
            if full_page
            else f"PNG-LOC:{self.page.current_url}:{self.selector}".encode("utf-8")
        )
        if path is not None:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(payload)
        return payload


class _RunnerFakePage:
    def __init__(
        self,
        *,
        missing_values: set[str] | None = None,
        failing_targets: set[str] | None = None,
    ) -> None:
        self.missing_values = missing_values or set()
        self.failing_targets = failing_targets or set()
        self.current_url = ""
        self.navigated_urls: list[str] = []

    async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 15_000) -> None:
        self.current_url = url
        self.navigated_urls.append(url)

    async def wait_for_load_state(self, state: str = "networkidle", timeout: int = 10_000) -> None:
        return None

    async def wait_for_timeout(self, timeout: int) -> None:
        return None

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(page=self, selector=selector)

    def get_by_role(self, role: str, name: str | None = None, **kwargs: Any) -> _FakeLocator:
        key = f"role:{role}|name={name}" if name is not None else f"role:{role}"
        return _FakeLocator(page=self, selector=key)

    def get_by_label(self, text: str, **kwargs: Any) -> _FakeLocator:
        return _FakeLocator(page=self, selector=text)

    def get_by_text(self, text: str, **kwargs: Any) -> _FakeLocator:
        return _FakeLocator(page=self, selector=text)

    async def screenshot(
        self,
        path: str | Path | None = None,
        full_page: bool = True,
        **kwargs: Any,
    ) -> bytes:
        payload = f"PNG-PAGE:{self.current_url}:{full_page}".encode("utf-8")
        if path is not None:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(payload)
        return payload


class _RunnerFakeBrowserService:
    def __init__(self, pages_by_session: dict[str, _RunnerFakePage]) -> None:
        self.pages_by_session = pages_by_session
        self.shutdown_called = False

    def list_sessions(self) -> list[Any]:
        return []

    async def get_session_page(self, session_id: str) -> _RunnerFakePage:
        return self.pages_by_session[session_id]

    async def test_login(self, device_id: str, options: Any | None = None) -> Any:
        sid = f"sess-{device_id.lower()}"
        if sid not in self.pages_by_session:
            self.pages_by_session[sid] = _RunnerFakePage()
        return type(
            "LoginTestResult",
            (),
            {
                "device_id": device_id,
                "session_id": sid,
                "authenticated": True,
                "message": "Authenticated",
            },
        )()

    async def close_session(self, session_id: str) -> None:
        self.pages_by_session.pop(session_id, None)

    async def ensure_session(self, device_id: str, session_id: str | None = None) -> Any:
        sid = session_id or f"sess-{device_id.lower()}"
        if sid not in self.pages_by_session:
            self.pages_by_session[sid] = _RunnerFakePage()
        return type("Session", (), {"session_id": sid, "device_id": device_id})()

    async def get_page(self, session_id: str) -> _RunnerFakePage:
        return self.pages_by_session[session_id]

    def build_route_url(self, device: Any, route: str) -> str:
        base = (
            getattr(device, "base_url", None)
            or getattr(device, "management_address", None)
            or "https://10.0.0.1"
        )
        if route.startswith("http"):
            return route
        if not route.startswith("/"):
            route = "/" + route
        return f"{str(base).rstrip('/')}{route}"

    async def shutdown(self) -> None:
        self.shutdown_called = True


def _seed_device_and_group(root_dir: Path) -> tuple[str, str, TargetGroup]:
    device_id = "FW-5580-CORE"
    device_record = {
        "device_id": device_id,
        "name": "Core PA-5580",
        "management_address": "https://10.192.168.1",
        "credential_ref": "env:PAN_FW_5580_CORE",
        "base_url": "https://10.192.168.1",
        "family": "PA-5580",
        "panos_minor": "11.1",
    }

    config_dir = root_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "devices.json").write_text(
        json.dumps({"devices": [device_record]}, indent=2),
        encoding="utf-8",
    )

    group_id = "pa-5580-audit"
    targets = [
        DiscoveryTarget(
            target_id="t-policy",
            label="security_rules",
            route_url="https://10.192.168.1/php/ztp_gate.php#policies",
            capture_mode="element",
            primary_locator=CandidateLocator(
                strategy=LocatorStrategy.ROLE,
                value="role:grid|name=Old Rules Grid",
                score=0.9,
                match_count=1,
                unique=True,
            ),
            fallback_locators=[
                CandidateLocator(
                    strategy=LocatorStrategy.CSS,
                    value="div.rules-grid",
                    score=0.7,
                    match_count=1,
                    unique=True,
                ),
            ],
        ),
        DiscoveryTarget(
            target_id="t-nat",
            label="nat_rules",
            route_url="https://10.192.168.1/php/ztp_gate.php#nat",
            capture_mode="element",
            primary_locator=CandidateLocator(
                strategy=LocatorStrategy.CSS,
                value="#nat-broken-target",
                score=0.8,
                match_count=1,
                unique=True,
            ),
        ),
    ]

    discovery_svc = DiscoveryService(
        root_dir=root_dir,
        browser_service=_RunnerFakeBrowserService({}),  # type: ignore[arg-type]
    )
    group = discovery_svc.save_targets(
        SaveTargetsRequest(
            group_id=group_id,
            name="PA-5580 Audit Group",
            family="PA-5580",
            panos_minor="11.1",
            targets=targets,
            replace_existing=True,
        )
    )
    return device_id, group_id, group


def test_execute_target_group_run_fallback_partial_failure_and_sha256(tmp_path: Path) -> None:
    device_id, _, group = _seed_device_and_group(tmp_path)
    fake_page = _RunnerFakePage(
        missing_values={"role:grid|name=Old Rules Grid"},
        failing_targets={"#nat-broken-target"},
    )

    run_id = "run_test_fallback_001"
    run_dir = tmp_path / "artifacts" / "runs" / run_id

    manifest = asyncio.run(
        execute_target_group_run(
            fake_page,  # type: ignore[arg-type]
            run_id=run_id,
            device_id=device_id,
            group=group,
            run_dir=run_dir,
            session_id="sess-1",
            continue_on_error=True,
        )
    )

    assert manifest.status == RunStatus.PARTIAL
    assert manifest.total_targets == 2
    assert manifest.captured_count == 0
    assert manifest.fallback_count == 1
    assert manifest.failed_count == 1

    first, second = manifest.results
    assert first.status == TargetCaptureStatus.FALLBACK_USED
    assert first.used_strategy == LocatorStrategy.CSS
    assert first.used_locator_value == "div.rules-grid"
    assert first.artifact_filename is not None

    artifact_path = run_dir / first.artifact_filename
    assert artifact_path.exists()
    expected_sha = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    assert first.sha256 == expected_sha

    assert second.status == TargetCaptureStatus.FAILED
    assert second.artifact_filename is None


def test_runs_api_create_list_get_and_artifact_download(tmp_path: Path) -> None:
    device_id, group_id, _ = _seed_device_and_group(tmp_path)
    app = create_app(root_dir=tmp_path)
    fake_page = _RunnerFakePage(
        missing_values={"role:grid|name=Old Rules Grid"},
        failing_targets={"#nat-broken-target"},
    )
    browser_svc = _RunnerFakeBrowserService({"sess-live": fake_page})
    discovery_svc = DiscoveryService(root_dir=tmp_path, browser_service=browser_svc)
    device_svc = DeviceService(root_dir=tmp_path)
    run_svc = AuditRunService(
        root_dir=tmp_path,
        browser_service=browser_svc,
        discovery_service=discovery_svc,
        device_service=device_svc,
    )

    manifest = asyncio.run(
        run_svc.start_run(
            CreateRunRequest(
                device_id=device_id,
                group_id=group_id,
                session_id="sess-live",
                continue_on_error=True,
            )
        )
    )

    with TestClient(app) as client:
        list_res = client.get("/api/runs")
        assert list_res.status_code == 200
        runs = list_res.json()["data"]
        assert any(r["run_id"] == manifest.run_id for r in runs)

        get_res = client.get(f"/api/runs/{manifest.run_id}")
        assert get_res.status_code == 200
        assert get_res.json()["data"]["run_id"] == manifest.run_id

        artifact_name = manifest.results[0].artifact_filename
        dl_res = client.get(f"/api/runs/{manifest.run_id}/artifacts/{artifact_name}")
        assert dl_res.status_code == 200
        assert dl_res.headers["content-type"].startswith("image/png")