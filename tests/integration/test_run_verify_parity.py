from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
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


def _seed_run_with_artifact(tmp_path: Path, run_id: str) -> tuple[Path, Path]:
    run_dir = tmp_path / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    artifact_name = "01_security_rules_t-policy.png"
    artifact_path = run_dir / artifact_name
    png_bytes = b"\x89PNG\r\n\x1a\nparity-test-png"
    artifact_path.write_bytes(png_bytes)
    digest = hashlib.sha256(png_bytes).hexdigest()

    now = datetime(2026, 12, 20, 15, 45, 0, tzinfo=timezone.utc)
    manifest = AuditRunManifest(
        run_id=run_id,
        device_id="FW-5580-CORE",
        group_id="pa-5580-audit",
        family="PA-5580",
        panos_minor="11.1",
        status=RunStatus.COMPLETED,
        started_at=now,
        completed_at=now,
        session_id="sess-parity",
        total_targets=1,
        captured_count=1,
        fallback_count=0,
        failed_count=0,
        results=[
            RunTargetResult(
                target_id="t-policy",
                label="security_rules",
                route_url="https://10.192.168.1/php/ztp_gate.php#policies",
                capture_mode="element",
                status=TargetCaptureStatus.CAPTURED,
                artifact_filename=artifact_name,
                sha256=digest,
                duration_ms=120,
            )
        ],
    )
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    return run_dir, artifact_path


@pytest.mark.parametrize("case", ["ok", "missing", "tampered"])
def test_verify_run_cli_and_api_payload_parity(tmp_path: Path, case: str) -> None:
    run_id = f"run_20261220T154500Z_{case}001"
    _, artifact_path = _seed_run_with_artifact(tmp_path, run_id)

    if case == "missing":
        artifact_path.unlink()
        expected_exit_code = 2
        expected_verified = False
    elif case == "tampered":
        artifact_path.write_bytes(b"\x89PNG\r\n\x1a\ntampered-bytes")
        expected_exit_code = 2
        expected_verified = False
    else:
        expected_exit_code = 0
        expected_verified = True

    cli_res = runner.invoke(
        run_app,
        ["verify-run", run_id, "--json", "--root", str(tmp_path)],
    )
    assert cli_res.exit_code == expected_exit_code, cli_res.stdout
    cli_payload = json.loads(cli_res.stdout)

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        api_res = client.get(f"/api/runs/{run_id}/verify")
        assert api_res.status_code == 200, api_res.text
        api_body = api_res.json()

    api_payload = api_body["data"] if isinstance(api_body, dict) and "data" in api_body else api_body

    assert cli_payload == api_payload
    assert api_payload["run_id"] == run_id
    assert api_payload["verified"] is expected_verified
    assert api_payload["counts"][case] == 1


def test_verify_run_unknown_id_cli_and_api_error_parity(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_missing9"

    cli_res = runner.invoke(
        run_app,
        ["verify-run", run_id, "--json", "--root", str(tmp_path)],
    )
    assert cli_res.exit_code != 0

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        api_res = client.get(f"/api/runs/{run_id}/verify")
        assert api_res.status_code == 404