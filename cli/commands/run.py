from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from backend.models.audit_run import (
    ArtifactVerificationStatus,
    AuditRunManifest,
    CreateRunRequest,
    PruneRunsRequest,
    RunStatus,
    TargetCaptureStatus,
)
from backend.models.responses import AppError
from backend.services.audit_run_service import AuditRunService
from backend.services.browser_service import BrowserService
from backend.services.config_service import ConfigService
from backend.services.device_service import DeviceService
from backend.services.discovery_service import DiscoveryService

app = typer.Typer(
    name="run",
    help="Execute saved TargetGroup screenshot audits and inspect run manifests.",
)
console = Console()


def _build_run_service(root_dir: Path) -> tuple[AuditRunService, BrowserService]:
    resolved_root = root_dir.resolve()
    config_service = ConfigService(root_dir=resolved_root)
    device_service = DeviceService(root_dir=resolved_root)
    browser_service = BrowserService(
        root_dir=resolved_root,
        device_service=device_service,
        config_service=config_service,
    )
    discovery_service = DiscoveryService(
        root_dir=resolved_root,
        browser_service=browser_service,
    )
    run_service = AuditRunService(
        root_dir=resolved_root,
        browser_service=browser_service,
        discovery_service=discovery_service,
        device_service=device_service,
    )
    return run_service, browser_service


def _status_style(status: RunStatus) -> str:
    return {
        RunStatus.COMPLETED: "green",
        RunStatus.PARTIAL: "yellow",
        RunStatus.FAILED: "red",
    }[status]


def _format_bytes(num_bytes: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(num_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{int(size)} B"


def _print_manifest_tables(manifest: AuditRunManifest, root_dir: Path) -> None:
    summary = Table(title=f"Audit Run Summary - {manifest.run_id}")
    summary.add_column("Field", style="cyan")
    summary.add_column("Value")
    summary.add_row("Device", manifest.device_id)
    summary.add_row("Target Group", manifest.group_id)
    summary.add_row("Model / PAN-OS", f"{manifest.family or '-'} / {manifest.panos_minor or '-'}")
    style = _status_style(manifest.status)
    summary.add_row("Status", f"[{style}]{manifest.status.value}[/{style}]")
    summary.add_row("Session ID", manifest.session_id or "-")
    summary.add_row("Started (UTC)", manifest.started_at.isoformat())
    summary.add_row("Completed (UTC)", manifest.completed_at.isoformat())
    summary.add_row(
        "Targets",
        f"total={manifest.total_targets} captured={manifest.captured_count} "
        f"fallback={manifest.fallback_count} failed={manifest.failed_count}",
    )
    summary.add_row("Artifact Dir", str(root_dir.resolve() / "artifacts" / "runs" / manifest.run_id))
    console.print(summary)

    detail = Table(title="Per-Target Results")
    detail.add_column("#", justify="right", style="dim")
    detail.add_column("Target")
    detail.add_column("Mode")
    detail.add_column("Status")
    detail.add_column("Duration")
    detail.add_column("Locator Used")
    detail.add_column("Artifact / SHA-256 / Error", overflow="fold")

    for idx, item in enumerate(manifest.results, start=1):
        target_style = {
            TargetCaptureStatus.CAPTURED: "green",
            TargetCaptureStatus.FALLBACK_USED: "yellow",
            TargetCaptureStatus.FAILED: "red",
        }[item.status]
        locator_used = (
            f"{item.used_strategy.value}:{item.used_locator_value}"
            if item.used_strategy and item.used_locator_value
            else "-"
        )
        if item.artifact_filename:
            digest_short = (item.sha256 or "")[:12]
            note = f"{item.artifact_filename} ({digest_short})" if digest_short else item.artifact_filename
        else:
            note = item.error or "-"

        detail.add_row(
            str(idx),
            f"{item.label} ({item.target_id})",
            item.capture_mode,
            f"[{target_style}]{item.status.value}[/{target_style}]",
            f"{item.duration_ms} ms",
            locator_used,
            note,
        )
    console.print(detail)


@app.command("audit")
def audit(
    device_id: Annotated[str, typer.Option("--device", "-d", help="Registered PAN-OS device ID.")],
    group_id: Annotated[str, typer.Option("--group", "-g", help="Saved TargetGroup ID (e.g. pa-5580-audit).")],
    session_id: Annotated[str | None, typer.Option("--session", "-s", help="Reuse an active browser session ID.")] = None,
    target_id: Annotated[list[str] | None, typer.Option("--target", "-t", help="Limit execution to specific target ID(s).")] = None,
    timeout_ms: Annotated[int, typer.Option("--timeout-ms", help="Per-capture timeout in milliseconds.")] = 15_000,
    stop_on_error: Annotated[bool, typer.Option("--stop-on-error", help="Abort run on first failed target.")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Print full manifest JSON instead of summary tables.")] = False,
    root_dir: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
) -> None:
    """Execute a saved TargetGroup audit against a PAN-OS device and print the manifest summary."""
    run_service, browser_service = _build_run_service(root_dir)
    req = CreateRunRequest(
        device_id=device_id,
        group_id=group_id,
        session_id=session_id,
        continue_on_error=not stop_on_error,
        target_ids=target_id or None,
        capture_timeout_ms=timeout_ms,
    )

    async def _execute() -> AuditRunManifest:
        try:
            return await run_service.start_run(req)
        finally:
            await browser_service.shutdown()

    try:
        manifest = asyncio.run(_execute())
    except Exception as exc:
        console.print(f"[bold red]Audit run failed:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(manifest.model_dump(mode="json"), indent=2))
    else:
        _print_manifest_tables(manifest, root_dir)

    if manifest.status == RunStatus.FAILED:
        raise typer.Exit(code=2)


@app.command("list-runs")
def list_runs(
    status: Annotated[RunStatus | None, typer.Option("--status", help="Filter runs by status (completed, partial, failed).")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", min=1, help="Maximum number of runs to display.")] = 20,
    json_output: Annotated[bool, typer.Option("--json", help="Print run summaries as JSON.")] = False,
    root_dir: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
) -> None:
    """List saved audit run manifests under artifacts/runs/."""
    run_service, _ = _build_run_service(root_dir)
    runs = run_service.list_runs()
    if status is not None:
        runs = [r for r in runs if r.status == status]
    runs = runs[:limit]

    if json_output:
        typer.echo(json.dumps([r.model_dump(mode="json") for r in runs], indent=2))
        return

    table = Table(title="Saved Audit Runs")
    table.add_column("Run ID", style="cyan", overflow="fold")
    table.add_column("Device")
    table.add_column("Group")
    table.add_column("Status", no_wrap=True)
    table.add_column("Total", justify="right")
    table.add_column("Captured", justify="right")
    table.add_column("Fallback", justify="right")
    table.add_column("Failed", justify="right")
    table.add_column("Started (UTC)")

    for item in runs:
        style = _status_style(item.status)
        table.add_row(
            item.run_id,
            item.device_id,
            item.group_id,
            f"[{style}]{item.status.value}[/{style}]",
            str(item.total_targets),
            str(item.captured_count),
            str(item.fallback_count),
            str(item.failed_count),
            item.started_at.strftime("%Y-%m-%d %H:%M:%S"),
        )

    console.print(table)


@app.command("show-run")
def show_run(
    run_id: Annotated[str, typer.Argument(help="Audit run ID (e.g. run_20261220T154500Z_a1b2c3d4).")],
    json_output: Annotated[bool, typer.Option("--json", help="Print the full manifest.json payload.")] = False,
    root_dir: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
) -> None:
    """Inspect a saved audit run manifest and its per-target artifacts."""
    run_service, _ = _build_run_service(root_dir)
    try:
        manifest = run_service.get_run(run_id)
    except AppError as exc:
        console.print(f"[bold red]Unable to load run:[/bold red] {exc.message}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(manifest.model_dump(mode="json"), indent=2))
        return

    _print_manifest_tables(manifest, root_dir)


@app.command("verify-run")
def verify_run(
    run_id: Annotated[str, typer.Argument(help="Audit run ID (e.g. run_20261220T154500Z_a1b2c3d4).")],
    json_output: Annotated[bool, typer.Option("--json", help="Print verification report as JSON.")] = False,
    root_dir: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
) -> None:
    """Recompute SHA-256 hashes for artifacts under artifacts/runs/<run_id> and flag issues."""
    run_service, _ = _build_run_service(root_dir)
    try:
        report = run_service.verify_run(run_id)
    except AppError as exc:
        console.print(f"[bold red]Unable to load run:[/bold red] {exc.message}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(json.dumps(report.model_dump(mode="json"), indent=2))
    else:
        table = Table(title=f"Artifact Integrity Check - {report.run_id}")
        table.add_column("Target")
        table.add_column("Artifact")
        table.add_column("Status")
        table.add_column("Expected SHA-256")
        table.add_column("Actual SHA-256")
        table.add_column("Detail")

        style_map = {
            ArtifactVerificationStatus.OK: "green",
            ArtifactVerificationStatus.SKIPPED: "dim",
            ArtifactVerificationStatus.MISSING: "red",
            ArtifactVerificationStatus.TAMPERED: "bold red",
            ArtifactVerificationStatus.HASH_MISSING: "yellow",
        }
        for c in report.artifacts:
            st = style_map.get(c.status, "white")
            table.add_row(
                f"{c.label} ({c.target_id})",
                c.artifact_filename or "-",
                f"[{st}]{c.status.value}[/{st}]",
                (c.expected_sha256 or "-")[:12],
                (c.actual_sha256 or "-")[:12],
                c.detail,
            )
        console.print(table)
        counts = report.counts
        console.print(
            f"Summary: ok={counts.ok} missing={counts.missing} "
            f"tampered={counts.tampered} hash_missing={counts.hash_missing} skipped={counts.skipped}"
        )

    if not report.verified:
        raise typer.Exit(code=2)


@app.command("prune-runs")
def prune_runs(
    older_than_days: Annotated[
        int | None,
        typer.Option("--older-than-days", min=0, help="Only prune runs started before this many days ago."),
    ] = None,
    keep_last: Annotated[
        int | None,
        typer.Option("--keep-last", min=0, help="Always keep the N most recent runs (after status filter)."),
    ] = None,
    status: Annotated[
        RunStatus | None,
        typer.Option("--status", help="Only consider runs matching this status (completed, partial, failed)."),
    ] = None,
    include_corrupt: Annotated[
        bool,
        typer.Option("--include-corrupt", help="Also target run directories with missing or malformed manifest.json."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview matching run directories without deleting them."),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("--yes", "-y", help="Delete matching run directories without prompting."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Print pruning report as JSON.")] = False,
    root_dir: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
) -> None:
    """Delete old audit run artifact directories under artifacts/runs/."""
    run_service, _ = _build_run_service(root_dir)
    req = PruneRunsRequest(
        older_than_days=older_than_days,
        keep_last=keep_last,
        status=status,
        include_corrupt=include_corrupt,
        dry_run=True,
    )

    try:
        preview = run_service.prune_runs(req)
    except AppError as exc:
        console.print(f"[bold red]Prune failed:[/bold red] {exc.message}")
        raise typer.Exit(code=1) from exc

    report = preview
    if not dry_run and preview.matched_count > 0:
        if not yes and not json_output:
            runs_dir = root_dir.resolve() / "artifacts" / "runs"
            confirmed = typer.confirm(
                f"Delete {preview.matched_count} audit run directory(ies) under {runs_dir}?"
            )
            if not confirmed:
                console.print("Prune cancelled.")
                raise typer.Exit(code=0)
        report = run_service.prune_runs(req.model_copy(update={"dry_run": False}))

    if json_output:
        typer.echo(json.dumps(report.model_dump(mode="json"), indent=2))
        return

    table = Table(title="Audit Run Prune Plan" if dry_run else "Audit Run Prune Results")
    table.add_column("Run ID", style="cyan", no_wrap=True, overflow="fold")
    table.add_column("Status")
    table.add_column("Started (UTC)")
    table.add_column("Size", justify="right")
    table.add_column("Action")
    table.add_column("Reason")

    for item in report.runs:
        action = "would delete" if dry_run else ("deleted" if item.deleted else "skipped")
        style = _status_style(item.status)
        table.add_row(
            item.run_id,
            f"[{style}]{item.status.value}[/{style}]",
            item.started_at.isoformat(),
            _format_bytes(item.size_bytes),
            action,
            item.reason,
        )

    console.print(table)
    console.print(
        f"Summary: matched={report.matched_count} deleted={report.deleted_count} "
        f"{'reclaimable' if dry_run else 'reclaimed'}={_format_bytes(report.reclaimed_bytes)}"
    )
    if report.corrupt_runs:
        console.print(
            f"Corrupt/missing-manifest dirs detected ({len(report.corrupt_runs)}): "
            + ", ".join(report.corrupt_runs)
        )