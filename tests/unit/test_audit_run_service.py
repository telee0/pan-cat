from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.models.audit_run import AuditRunManifest, CreateRunRequest, RunStatus
from backend.models.discovery import DiscoveryTarget
from backend.models.session import BrowserLaunchOptions, LoginTestResult, SessionState
from backend.services.audit_run_service import AuditRunService


def _make_device(
    device_id: str = "PA-5580-120",
    management_address: str = "192.0.2.10",
    management_port: int = 443,
    ignore_https_errors: bool | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        device_id=device_id,
        management_address=management_address,
        management_port=management_port,
        base_url=None,
        family="panos",
        panos_minor="11.1",
        ignore_https_errors=ignore_https_errors,
        verify_ssl=None,
    )


def _make_group(group_id: str = "pa-5580-120-audit") -> SimpleNamespace:
    target = DiscoveryTarget(
        target_id="t1",
        label="Dashboard",
        route_url="/php/dashboard.php",
    )
    return SimpleNamespace(
        group_id=group_id,
        targets=[target],
        family="panos",
        panos_minor="11.1",
        model_copy=lambda update=None: SimpleNamespace(
            group_id=group_id,
            targets=(update or {}).get("targets", [target]),
            family=(update or {}).get("family", "panos"),
            panos_minor=(update or {}).get("panos_minor", "11.1"),
        ),
    )


def _make_manifest(run_id: str, device_id: str, group_id: str) -> AuditRunManifest:
    now = datetime.now(timezone.utc)
    return AuditRunManifest(
        run_id=run_id,
        device_id=device_id,
        group_id=group_id,
        family="panos",
        panos_minor="11.1",
        status=RunStatus.COMPLETED,
        started_at=now,
        completed_at=now,
        total_targets=1,
        captured_count=1,
        fallback_count=0,
        failed_count=0,
        results=[],
    )


def _make_service(tmp_path: Path, browser_service: MagicMock) -> AuditRunService:
    device_service = MagicMock()
    device_service.get_device.return_value = _make_device()

    discovery_service = MagicMock()
    discovery_service.get_group.return_value = _make_group()

    return AuditRunService(
        root_dir=tmp_path,
        browser_service=browser_service,
        discovery_service=discovery_service,
        device_service=device_service,
    )


def test_start_run_reuses_existing_session_and_does_not_close_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing_session = SimpleNamespace(
        session_id="SES-EXISTING",
        device_id="PA-5580-120",
        state=SessionState.AUTHENTICATED,
    )

    browser_service = MagicMock()
    browser_service.list_sessions.return_value = [existing_session]
    browser_service.test_login = AsyncMock()
    browser_service.get_session_page = AsyncMock(return_value=MagicMock())
    browser_service.close_session = AsyncMock()
    del browser_service.build_route_url

    mock_runner = AsyncMock(side_effect=RuntimeError("capture exploded"))
    monkeypatch.setattr(
        "backend.services.audit_run_service.execute_target_group_run",
        mock_runner,
    )

    svc = _make_service(tmp_path, browser_service)
    req = CreateRunRequest(device_id="PA-5580-120", group_id="pa-5580-120-audit")

    with pytest.raises(RuntimeError, match="capture exploded"):
        asyncio.run(svc.start_run(req))

    browser_service.test_login.assert_not_awaited()
    browser_service.get_session_page.assert_awaited_once_with("SES-EXISTING")
    browser_service.close_session.assert_not_awaited()

    called_group = mock_runner.await_args.kwargs["group"]
    assert called_group.targets[0].route_url == "https://192.0.2.10:443/php/dashboard.php"


def test_start_run_auto_login_passes_keep_open_and_keeps_session_on_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser_service = MagicMock()
    browser_service.list_sessions.return_value = []
    browser_service.test_login = AsyncMock(
        return_value=LoginTestResult(
            device_id="PA-5580-120",
            session_id="SES-AUTO-1",
            authenticated=True,
            current_url="https://192.0.2.10:443/",
            message="Authenticated to PAN-OS Web UI.",
        )
    )
    browser_service.get_session_page = AsyncMock(return_value=MagicMock())
    browser_service.close_session = AsyncMock()
    del browser_service.build_route_url

    async def fake_runner(*args, **kwargs):
        manifest = _make_manifest(
            run_id=kwargs["run_id"],
            device_id=kwargs["device_id"],
            group_id=kwargs["group"].group_id,
        )
        run_dir = Path(kwargs["run_dir"])
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_text(
            manifest.model_dump_json(indent=2),
            encoding="utf-8",
        )
        return manifest

    mock_runner = AsyncMock(side_effect=fake_runner)
    monkeypatch.setattr(
        "backend.services.audit_run_service.execute_target_group_run",
        mock_runner,
    )

    svc = _make_service(tmp_path, browser_service)
    req = CreateRunRequest(device_id="PA-5580-120", group_id="pa-5580-120-audit")

    manifest = asyncio.run(svc.start_run(req))

    assert manifest.status == RunStatus.COMPLETED
    browser_service.test_login.assert_awaited_once()
    call_args = browser_service.test_login.await_args
    assert call_args.args[0] == "PA-5580-120"

    launch_opts = call_args.kwargs["options"]
    assert isinstance(launch_opts, BrowserLaunchOptions)
    assert launch_opts.keep_open is True
    assert launch_opts.ignore_https_errors is True

    browser_service.get_session_page.assert_awaited_once_with("SES-AUTO-1")
    browser_service.close_session.assert_not_awaited()


def test_start_run_closes_auto_created_session_in_finally_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser_service = MagicMock()
    browser_service.list_sessions.return_value = []
    browser_service.test_login = AsyncMock(
        return_value=LoginTestResult(
            device_id="PA-5580-120",
            session_id="SES-AUTO-FAIL",
            authenticated=True,
            current_url="https://192.0.2.10:443/",
            message="Authenticated to PAN-OS Web UI.",
        )
    )
    browser_service.get_session_page = AsyncMock(return_value=MagicMock())
    browser_service.close_session = AsyncMock()
    del browser_service.build_route_url

    mock_runner = AsyncMock(side_effect=RuntimeError("runner failed"))
    monkeypatch.setattr(
        "backend.services.audit_run_service.execute_target_group_run",
        mock_runner,
    )

    svc = _make_service(tmp_path, browser_service)
    req = CreateRunRequest(device_id="PA-5580-120", group_id="pa-5580-120-audit")

    with pytest.raises(RuntimeError, match="runner failed"):
        asyncio.run(svc.start_run(req))

    browser_service.close_session.assert_awaited_once_with("SES-AUTO-FAIL")