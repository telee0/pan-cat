from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from typer.testing import CliRunner

from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus
from cli.commands.run import app

runner = CliRunner()


def _write_run_fixture(
    root_dir: Path,
    *,
    run_id: str = "run_20261220T154500Z_a1b2c3d4",
    png_bytes_by_name: dict[str, bytes],
    manifest_hashes: dict[str, str | None],
) -> Path:
    run_dir = root_dir / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    for filename, content in png_bytes_by_name.items():
        (run_dir / filename).write_bytes(content)

    now = datetime(2026, 12, 20, 15, 45, 0, tzinfo=timezone.utc)
    results = [
        RunTargetResult(
            target_id=f"t-{idx}",
            label=filename.removesuffix(".png"),
            route_url="https://10.0.0.1/php/ztp_gate.php#policies",
            capture_mode="element",
            status=TargetCaptureStatus.CAPTURED,
            artifact_filename=filename,
            sha256=manifest_hashes.get(filename),
            duration_ms=120,
        )
        for idx, filename in enumerate(manifest_hashes, start=1)
    ]

    manifest = AuditRunManifest(
        run_id=run_id,
        device_id="FW-5580-CORE",
        group_id="pa-5580-audit",
        family="PA-5580",
        panos_minor="11.1",
        status=RunStatus.COMPLETED,
        started_at=now,
        completed_at=now,
        session_id="sess-1",
        total_targets=len(results),
        captured_count=len(results),
        results=results,
    )
    (run_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return run_dir


def test_verify_run_all_ok(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_ok000001"
    png_a = b"\x89PNG\r\n\x1a\npolicy-rules"
    png_b = b"\x89PNG\r\n\x1a\nha-status"
    _write_run_fixture(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": png_a, "02_ha.png": png_b},
        manifest_hashes={
            "01_rules.png": hashlib.sha256(png_a).hexdigest(),
            "02_ha.png": hashlib.sha256(png_b).hexdigest(),
        },
    )

    result = runner.invoke(app, ["verify-run", run_id, "--root", str(tmp_path), "--json"])
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["run_id"] == run_id
    assert payload["verified"] is True
    assert payload["counts"] == {
        "ok": 2,
        "missing": 0,
        "tampered": 0,
        "hash_missing": 0,
        "skipped": 0,
    }


def test_verify_run_flags_missing_png(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_miss0001"
    png_a = b"\x89PNG\r\n\x1a\npolicy-rules"
    png_b = b"\x89PNG\r\n\x1a\nha-status"
    _write_run_fixture(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": png_a},  # 02_ha.png intentionally omitted
        manifest_hashes={
            "01_rules.png": hashlib.sha256(png_a).hexdigest(),
            "02_ha.png": hashlib.sha256(png_b).hexdigest(),
        },
    )

    result = runner.invoke(app, ["verify-run", run_id, "--root", str(tmp_path), "--json"])
    assert result.exit_code == 2

    payload = json.loads(result.stdout)
    assert payload["verified"] is False
    assert payload["counts"]["ok"] == 1
    assert payload["counts"]["missing"] == 1

    by_file = {item["artifact_filename"]: item for item in payload["artifacts"]}
    assert by_file["02_ha.png"]["status"] == "missing"
    assert by_file["02_ha.png"]["actual_sha256"] is None


def test_verify_run_flags_tampered_png(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_tamp0001"
    original_png = b"\x89PNG\r\n\x1a\noriginal-evidence"
    tampered_png = b"\x89PNG\r\n\x1a\ntampered-evidence"
    expected_sha = hashlib.sha256(original_png).hexdigest()

    _write_run_fixture(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": tampered_png},
        manifest_hashes={"01_rules.png": expected_sha},
    )

    result = runner.invoke(app, ["verify-run", run_id, "--root", str(tmp_path), "--json"])
    assert result.exit_code == 2

    payload = json.loads(result.stdout)
    assert payload["verified"] is False
    assert payload["counts"]["tampered"] == 1

    entry = payload["artifacts"][0]
    assert entry["status"] == "tampered"
    assert entry["expected_sha256"] == expected_sha
    assert entry["actual_sha256"] == hashlib.sha256(tampered_png).hexdigest()