from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from backend.main import create_app
from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus
from cli.commands.run import app as run_cli_app

runner = CliRunner()


def _write_run(
    root_dir: Path,
    *,
    run_id: str,
    started_at: datetime,
    status: RunStatus,
    payload: bytes,
) -> Path:
    run_dir = root_dir / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    artifact_name = "01_rules.png"
    (run_dir / artifact_name).write_bytes(payload)

    manifest = AuditRunManifest(
        run_id=run_id,
        device_id="FW-5580-CORE",
        group_id="pa-5580-audit",
        family="PA-5580",
        panos_minor="11.1",
        status=status,
        started_at=started_at,
        completed_at=started_at + timedelta(seconds=2),
        session_id="sess-1",
        total_targets=1,
        captured_count=1,
        results=[
            RunTargetResult(
                target_id="t-1",
                label="rules",
                route_url="https://10.0.0.1/php/ztp_gate.php#policies",
                capture_mode="element",
                status=TargetCaptureStatus.CAPTURED,
                artifact_filename=artifact_name,
                sha256="a" * 64,
                duration_ms=150,
            )
        ],
    )
    (run_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return run_dir


def _seed_identical_runs(root_dir: Path) -> None:
    now = datetime.now(timezone.utc)
    _write_run(
        root_dir,
        run_id="run_20261101T000000Z_old00001",
        started_at=now - timedelta(days=45),
        status=RunStatus.FAILED,
        payload=b"x" * 2048,
    )
    _write_run(
        root_dir,
        run_id="run_20261205T000000Z_mid00002",
        started_at=now - timedelta(days=10),
        status=RunStatus.PARTIAL,
        payload=b"y" * 1024,
    )
    _write_run(
        root_dir,
        run_id="run_20261220T000000Z_rec00003",
        started_at=now - timedelta(hours=2),
        status=RunStatus.COMPLETED,
        payload=b"z" * 512,
    )


def _seed_corrupt_runs(root_dir: Path) -> None:
    old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).timestamp()

    missing_manifest = root_dir / "artifacts" / "runs" / "run_20261101T010000Z_nomnf002"
    missing_manifest.mkdir(parents=True, exist_ok=True)
    (missing_manifest / "01_rules.png").write_bytes(b"orphan-bytes")
    os.utime(missing_manifest, (old_ts, old_ts))

    malformed_manifest = root_dir / "artifacts" / "runs" / "run_20261101T020000Z_badjs003"
    malformed_manifest.mkdir(parents=True, exist_ok=True)
    (malformed_manifest / "manifest.json").write_text("{not-valid-json", encoding="utf-8")
    os.utime(malformed_manifest, (old_ts, old_ts))


def _normalize_report(report: dict) -> dict:
    return {
        "dry_run": report["dry_run"],
        "matched_count": report["matched_count"],
        "deleted_count": report["deleted_count"],
        "reclaimed_bytes": report["reclaimed_bytes"],
        "corrupt_runs": sorted(report.get("corrupt_runs", [])),
        "runs": [
            {
                "run_id": item["run_id"],
                "status": item["status"],
                "size_bytes": item["size_bytes"],
                "deleted": item["deleted"],
                "reason": item["reason"],
            }
            for item in report["runs"]
        ],
    }


@pytest.mark.parametrize(
    ("cli_args", "api_payload"),
    [
        (
            ["--keep-last", "1", "--dry-run"],
            {"keep_last": 1, "dry_run": True},
        ),
        (
            ["--older-than-days", "30", "--yes"],
            {"older_than_days": 30, "dry_run": False},
        ),
        (
            ["--status", "failed", "--older-than-days", "7", "--yes"],
            {"status": "failed", "older_than_days": 7, "dry_run": False},
        ),
    ],
)
def test_prune_cli_and_api_parity(
    tmp_path: Path,
    cli_args: list[str],
    api_payload: dict,
) -> None:
    cli_root = tmp_path / "cli_root"
    api_root = tmp_path / "api_root"
    _seed_identical_runs(cli_root)
    _seed_identical_runs(api_root)

    cli_result = runner.invoke(
        run_cli_app,
        ["prune-runs", *cli_args, "--json", "--root", str(cli_root)],
    )
    assert cli_result.exit_code == 0, cli_result.stdout
    cli_report = json.loads(cli_result.stdout)

    api_app = create_app(root_dir=api_root)
    with TestClient(api_app) as client:
        api_res = client.post("/api/runs/prune", json=api_payload)
    assert api_res.status_code == 200, api_res.text
    api_body = api_res.json()
    assert api_body["success"] is True
    api_report = api_body["data"]

    assert _normalize_report(cli_report) == _normalize_report(api_report)

    cli_dirs = {p.name for p in (cli_root / "artifacts" / "runs").iterdir() if p.is_dir()}
    api_dirs = {p.name for p in (api_root / "artifacts" / "runs").iterdir() if p.is_dir()}
    assert cli_dirs == api_dirs


@pytest.mark.parametrize(
    ("cli_args", "api_payload"),
    [
        (
            ["--older-than-days", "30", "--include-corrupt", "--dry-run"],
            {"older_than_days": 30, "include_corrupt": True, "dry_run": True},
        ),
        (
            ["--older-than-days", "30", "--include-corrupt", "--yes"],
            {"older_than_days": 30, "include_corrupt": True, "dry_run": False},
        ),
        (
            ["--status", "failed", "--older-than-days", "30", "--include-corrupt", "--yes"],
            {
                "status": "failed",
                "older_than_days": 30,
                "include_corrupt": True,
                "dry_run": False,
            },
        ),
    ],
)
def test_prune_cli_and_api_include_corrupt_parity(
    tmp_path: Path,
    cli_args: list[str],
    api_payload: dict,
) -> None:
    cli_root = tmp_path / "cli_root"
    api_root = tmp_path / "api_root"
    for root in (cli_root, api_root):
        _seed_identical_runs(root)
        _seed_corrupt_runs(root)

    cli_result = runner.invoke(
        run_cli_app,
        ["prune-runs", *cli_args, "--json", "--root", str(cli_root)],
    )
    assert cli_result.exit_code == 0, cli_result.stdout
    cli_report = json.loads(cli_result.stdout)

    api_app = create_app(root_dir=api_root)
    with TestClient(api_app) as client:
        api_res = client.post("/api/runs/prune", json=api_payload)
    assert api_res.status_code == 200, api_res.text
    api_body = api_res.json()
    assert api_body["success"] is True
    api_report = api_body["data"]

    assert _normalize_report(cli_report) == _normalize_report(api_report)
    assert set(api_report["corrupt_runs"]) == {
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }

    cli_dirs = {p.name for p in (cli_root / "artifacts" / "runs").iterdir() if p.is_dir()}
    api_dirs = {p.name for p in (api_root / "artifacts" / "runs").iterdir() if p.is_dir()}
    assert cli_dirs == api_dirs