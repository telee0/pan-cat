from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from backend.models.responses import AppError, fail, ok
from backend.models.session import BrowserLaunchOptions
from backend.services.browser_service import BrowserService

browser_app = typer.Typer(name="browser", help="Backend Playwright session & PAN-OS login checks.")


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(payload, indent=2, default=str))
        return
    if payload.get("success"):
        data = payload.get("data")
        if isinstance(data, list):
            if not data:
                typer.echo("No active browser sessions.")
                return
            for item in data:
                typer.echo(
                    f"{item['session_id']}  device={item['device_id']}  "
                    f"state={item['state']}  url={item.get('current_url')}"
                )
        elif isinstance(data, dict):
            for k, v in data.items():
                typer.echo(f"{k}: {v}")
    else:
        err = payload.get("error") or {}
        typer.echo(f"Error [{err.get('code')}]: {err.get('message')}", err=True)


@browser_app.command("sessions")
def list_sessions(
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """List active browser sessions."""
    as_json = output.lower() == "json"
    svc = BrowserService(root_dir=root_dir)
    sessions = [s.model_dump(mode="json") for s in svc.list_sessions()]
    _emit(ok(sessions).model_dump(), as_json=as_json)


@browser_app.command("login-test")
def login_test(
    device_id: str,
    executable_path: Annotated[
        str | None,
        typer.Option("--executable-path", help="Optional local Chrome/Chromium binary fallback"),
    ] = None,
    insecure_tls: Annotated[bool, typer.Option("--insecure-tls")] = False,
    headed: Annotated[bool, typer.Option("--headed")] = False,
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """Test Playwright login against a registered PAN-OS device."""
    as_json = output.lower() == "json"
    svc = BrowserService(root_dir=root_dir)
    options = BrowserLaunchOptions(
        headless=not headed,
        ignore_https_errors=insecure_tls,
        executable_path=executable_path,
    )
    try:
        result = asyncio.run(svc.test_login(device_id, options=options))
        _emit(ok(result.model_dump(mode="json")).model_dump(), as_json=as_json)
        if not result.authenticated:
            sys.exit(1)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)