from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus


def _seed_run(
    root_dir: Path,
    *,
    run_id: str,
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
            duration_ms=110,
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


def test_verify_run_api_ok(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_apiok001"
    png_a = b"\x89PNG\r\n\x1a\nrules-grid"
    png_b = b"\x89PNG\r\n\x1a\nha-state"
    _seed_run(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": png_a, "02_ha.png": png_b},
        manifest_hashes={
            "01_rules.png": hashlib.sha256(png_a).hexdigest(),
            "02_ha.png": hashlib.sha256(png_b).hexdigest(),
        },
    )

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get(f"/api/runs/{run_id}/verify")

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["run_id"] == run_id
    assert data["verified"] is True
    assert data["counts"] == {
        "ok": 2,
        "missing": 0,
        "tampered": 0,
        "hash_missing": 0,
        "skipped": 0,
    }
    assert all(item["status"] == "ok" for item in data["artifacts"])


def test_verify_run_api_missing_png(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_apimiss1"
    png_a = b"\x89PNG\r\n\x1a\nrules-grid"
    png_b = b"\x89PNG\r\n\x1a\nha-state"
    _seed_run(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": png_a},
        manifest_hashes={
            "01_rules.png": hashlib.sha256(png_a).hexdigest(),
            "02_ha.png": hashlib.sha256(png_b).hexdigest(),
        },
    )

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get(f"/api/runs/{run_id}/verify")

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["verified"] is False
    assert data["counts"]["ok"] == 1
    assert data["counts"]["missing"] == 1

    by_name = {item["artifact_filename"]: item for item in data["artifacts"]}
    assert by_name["02_ha.png"]["status"] == "missing"
    assert by_name["02_ha.png"]["actual_sha256"] is None


def test_verify_run_api_tampered_png(tmp_path: Path) -> None:
    run_id = "run_20261220T154500Z_apitamp1"
    original = b"\x89PNG\r\n\x1a\noriginal-evidence"
    tampered = b"\x89PNG\r\n\x1a\naltered-evidence"
    expected_sha = hashlib.sha256(original).hexdigest()

    _seed_run(
        tmp_path,
        run_id=run_id,
        png_bytes_by_name={"01_rules.png": tampered},
        manifest_hashes={"01_rules.png": expected_sha},
    )

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get(f"/api/runs/{run_id}/verify")

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["verified"] is False
    assert data["counts"]["tampered"] == 1

    item = data["artifacts"][0]
    assert item["status"] == "tampered"
    assert item["expected_sha256"] == expected_sha
    assert item["actual_sha256"] == hashlib.sha256(tampered).hexdigest()


def test_verify_run_api_unknown_run_returns_404(tmp_path: Path) -> None:
    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get("/api/runs/run_does_not_exist/verify")

    assert res.status_code == 404
    body = res.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"