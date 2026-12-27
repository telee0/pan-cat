from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer

from backend.models.device import DeviceCreate, DeviceUpdate
from backend.models.responses import AppError, fail, ok
from backend.services.device_service import DeviceService

device_app = typer.Typer(name="device", help="Manage registered network devices.")


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(payload, indent=2, default=str))
        return
    if payload.get("success"):
        data = payload.get("data")
        if isinstance(data, list):
            if not data:
                typer.echo("No devices registered.")
                return
            for item in data:
                typer.echo(
                    f"{item['device_id']}  {item['name']}  "
                    f"{item['management_address']}:{item['management_port']}  "
                    f"status={item['status']}  enabled={item['enabled']}"
                )
        elif isinstance(data, dict):
            for k, v in data.items():
                typer.echo(f"{k}: {v}")
    else:
        err = payload.get("error") or {}
        typer.echo(f"Error [{err.get('code')}]: {err.get('message')}", err=True)


@device_app.command("list")
def list_devices(
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """List registered devices."""
    as_json = output.lower() == "json"
    try:
        svc = DeviceService(root_dir=root_dir)
        devices = [d.model_dump(mode="json") for d in svc.list_devices()]
        _emit(ok(devices).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


@device_app.command("add")
def add_device(
    device_id: Annotated[str, typer.Option("--id", prompt=True)],
    name: Annotated[str, typer.Option("--name", prompt=True)],
    address: Annotated[str, typer.Option("--address", prompt=True)],
    credential_ref: Annotated[str, typer.Option("--credential-ref", prompt=True)],
    port: Annotated[int, typer.Option("--port")] = 443,
    vendor: Annotated[str, typer.Option("--vendor")] = "paloalto",
    family: Annotated[str, typer.Option("--family")] = "panos",
    profile_id: Annotated[str, typer.Option("--profile")] = "panos-webui",
    disabled: Annotated[bool, typer.Option("--disabled")] = False,
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """Register a new device."""
    as_json = output.lower() == "json"
    try:
        svc = DeviceService(root_dir=root_dir)
        created = svc.create_device(
            DeviceCreate(
                device_id=device_id,
                name=name,
                vendor=vendor,
                family=family,
                management_address=address,
                management_port=port,
                profile_id=profile_id,
                credential_ref=credential_ref,
                enabled=not disabled,
            )
        )
        _emit(ok(created.model_dump(mode="json")).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


@device_app.command("show")
def show_device(
    device_id: str,
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """Show a single device record."""
    as_json = output.lower() == "json"
    try:
        svc = DeviceService(root_dir=root_dir)
        device = svc.get_device(device_id)
        _emit(ok(device.model_dump(mode="json")).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


@device_app.command("remove")
def remove_device(
    device_id: str,
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """Remove a device from inventory."""
    as_json = output.lower() == "json"
    try:
        svc = DeviceService(root_dir=root_dir)
        result = svc.delete_device(device_id)
        _emit(ok(result).model_dump(), as_json=as_json)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)


@device_app.command("test")
def test_device(
    device_id: str,
    root_dir: Annotated[Path | None, typer.Option("--root-dir")] = None,
    output: Annotated[str, typer.Option("--output")] = "text",
) -> None:
    """Test TCP connectivity to a registered device."""
    as_json = output.lower() == "json"
    try:
        svc = DeviceService(root_dir=root_dir)
        result = svc.test_connectivity(device_id)
        _emit(ok(result.model_dump(mode="json")).model_dump(), as_json=as_json)
        if not result.reachable:
            sys.exit(1)
    except AppError as exc:
        _emit(fail(exc.code, exc.message, context=exc.context).model_dump(), as_json=as_json)
        sys.exit(1)