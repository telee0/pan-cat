from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from backend.main import create_app
from backend.models.audit_run import (
    AuditRunManifest,
    RunStatus,
    RunTargetResult,
    TargetCaptureStatus,
)
from cli.commands.run import app as run_app

runner = CliRunner()


def _seed_runs(tmp_path: Path) -> list[str]:
    base = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    specs = [
        ("run_20261220T120000Z_aaa00001", RunStatus.COMPLETED, 0, "01_rules_t-1.png", "sha-1"),
        ("run_20261220T130000Z_bbb00002", RunStatus.PARTIAL, 1, "01_nat_t-2.png", "sha-2"),
        ("run_20261220T140000Z_ccc00003", RunStatus.FAILED, 2, None, None),
    ]
    run_ids: list[str] = []

    for idx, (run_id, status, offset_hours, artifact_name, digest) in enumerate(specs):
        run_dir = tmp_path / "artifacts" / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        if artifact_name:
            (run_dir / artifact_name).write_bytes(b"\x89PNG\r\n\x1a\ninspect-parity")

        started = base + timedelta(hours=offset_hours)
        completed = started + timedelta(seconds=12)
        results = [
            RunTargetResult(
                target_id=f"t-{idx + 1}",
                label="security_rules",
                route_url="https://10.192.168.1/php/ztp_gate.php#policies",
                capture_mode="element",
                status=(
                    TargetCaptureStatus.CAPTURED
                    if status == RunStatus.COMPLETED
                    else TargetCaptureStatus.FALLBACK_USED
                    if status == RunStatus.PARTIAL
                    else TargetCaptureStatus.FAILED
                ),
                artifact_filename=artifact_name,
                sha256=digest,
                duration_ms=450 + idx * 100,
                error=None if artifact_name else "Locator not found",
            )
        ]
        manifest = AuditRunManifest(
            run_id=run_id,
            device_id="FW-5580-CORE",
            group_id="pa-5580-audit",
            family="PA-5580",
            panos_minor="11.1",
            status=status,
            started_at=started,
            completed_at=completed,
            session_id=f"sess-{idx + 1}",
            total_targets=1,
            captured_count=1 if status == RunStatus.COMPLETED else 0,
            fallback_count=1 if status == RunStatus.PARTIAL else 0,
            failed_count=1 if status == RunStatus.FAILED else 0,
            results=results,
        )
        (run_dir / "manifest.json").write_text(
            json.dumps(manifest.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        run_ids.append(run_id)

    return run_ids


def _unwrap_api_data(body: object) -> object:
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


def test_list_runs_cli_and_api_payload_parity(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    cli_res = runner.invoke(run_app, ["list-runs", "--json", "--root", str(tmp_path)])
    assert cli_res.exit_code == 0, cli_res.stdout
    cli_runs = json.loads(cli_res.stdout)

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        api_res = client.get("/api/runs")
        assert api_res.status_code == 200, api_res.text
        api_runs = _unwrap_api_data(api_res.json())

    assert cli_runs == api_runs
    assert [r["run_id"] for r in api_runs] == [
        "run_20261220T140000Z_ccc00003",
        "run_20261220T130000Z_bbb00002",
        "run_20261220T120000Z_aaa00001",
    ]


def test_show_run_cli_and_api_payload_parity(tmp_path: Path) -> None:
    run_ids = _seed_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        for run_id in run_ids:
            cli_res = runner.invoke(
                run_app,
                ["show-run", run_id, "--json", "--root", str(tmp_path)],
            )
            assert cli_res.exit_code == 0, cli_res.stdout
            cli_manifest = json.loads(cli_res.stdout)

            api_res = client.get(f"/api/runs/{run_id}")
            assert api_res.status_code == 200, api_res.text
            api_manifest = _unwrap_api_data(api_res.json())

            assert cli_manifest == api_manifest
            assert api_manifest["run_id"] == run_id


def test_show_run_unknown_id_cli_and_api_error_parity(tmp_path: Path) -> None:
    missing_id = "run_20261220T199999Z_doesnot9"

    cli_res = runner.invoke(
        run_app,
        ["show-run", missing_id, "--json", "--root", str(tmp_path)],
    )
    assert cli_res.exit_code != 0

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        api_res = client.get(f"/api/runs/{missing_id}")
        assert api_res.status_code == 404