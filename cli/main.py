from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from backend.models.responses import AppError, fail, ok
from backend.services.config_service import ConfigService
from backend.utils.logging import configure_logging
from cli.commands.browser import browser_app
from cli.commands.device import device_app

app = typer.Typer(name="pan-cat", help="PAN CAT — PAN Collection and Automation Tool")
app.add_typer(device_app, name="device")
app.add_typer(browser_app, name="browser")


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        return
    if payload.get("success"):
        data = payload.get("data") or {}
        for k, v in data.items():
            typer.echo(f"{k}: {v}")
    else:
        err = payload.get("error") or {}
        typer.echo(f"Error [{err.get('code')}]: {err.get('message')}", err=True)


@app.command()
def health(
    root_dir: Annotated[Path | None, typer.Option("--root-dir", help="Workspace root")] = None,
    output: Annotated[str, typer.Option("--output", help="Output format: text or json")] = "text",
) -> None:
    """Check PAN CAT workspace and configuration health."""
    as_json = output.lower() == "json"
    try:
        svc = ConfigService(root_dir=root_dir)
        cfg = svc.load_application_config()
        configure_logging(cfg.logging, root_dir=svc.root_dir)
        summary = svc.get_health_summary()
        _emit(ok(summary).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


@app.command("config-show")
def config_show(
    root_dir: Annotated[Path | None, typer.Option("--root-dir", help="Workspace root")] = None,
    output: Annotated[str, typer.Option("--output", help="Output format: text or json")] = "text",
) -> None:
    """Display the active PAN CAT application configuration."""
    as_json = output.lower() == "json"
    try:
        svc = ConfigService(root_dir=root_dir)
        cfg = svc.load_application_config()
        _emit(ok(cfg.model_dump(mode="json")).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


if __name__ == "__main__":
    app()