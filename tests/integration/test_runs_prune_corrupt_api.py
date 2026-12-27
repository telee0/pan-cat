from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus


def _seed_valid_and_corrupt_runs(root_dir: Path) -> dict[str, Path]:
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(days=45)).timestamp()

    valid_id = "run_20261101T000000Z_valid001"
    valid_dir = root_dir / "artifacts" / "runs" / valid_id
    valid_dir.mkdir(parents=True, exist_ok=True)
    (valid_dir / "01_rules.png").write_bytes(b"\x89PNG\r\n\x1a\nevidence")
    manifest = AuditRunManifest(
        run_id=valid_id,
        device_id="FW-5580-CORE",
        group_id="pa-5580-audit",
        family="PA-5580",
        panos_minor="11.1",
        status=RunStatus.COMPLETED,
        started_at=now - timedelta(days=45),
        completed_at=now - timedelta(days=45) + timedelta(seconds=2),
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
                artifact_filename="01_rules.png",
                sha256="a" * 64,
                duration_ms=150,
            )
        ],
    )
    (valid_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    missing_manifest = root_dir / "artifacts" / "runs" / "run_20261101T010000Z_nomnf002"
    missing_manifest.mkdir(parents=True, exist_ok=True)
    (missing_manifest / "01_rules.png").write_bytes(b"orphan-bytes")
    os.utime(missing_manifest, (old_ts, old_ts))

    malformed_manifest = root_dir / "artifacts" / "runs" / "run_20261101T020000Z_badjs003"
    malformed_manifest.mkdir(parents=True, exist_ok=True)
    (malformed_manifest / "manifest.json").write_text("{not-valid-json", encoding="utf-8")
    os.utime(malformed_manifest, (old_ts, old_ts))

    return {
        "valid_old": valid_dir,
        "missing_manifest": missing_manifest,
        "malformed_manifest": malformed_manifest,
    }


def test_api_prune_include_corrupt_false_preserves_corrupt_dirs(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={"older_than_days": 30, "include_corrupt": False, "dry_run": False},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["matched_count"] == 1
    assert data["deleted_count"] == 1
    assert set(data["corrupt_runs"]) == {
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }
    assert not dirs["valid_old"].exists()
    assert dirs["missing_manifest"].exists()
    assert dirs["malformed_manifest"].exists()


def test_api_prune_include_corrupt_true_deletes_corrupt_dirs(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={"older_than_days": 30, "include_corrupt": True, "dry_run": False},
        )

    assert res.status_code == 200
    data = res.json()["data"]
    assert data["matched_count"] == 3
    assert data["deleted_count"] == 3
    for path in dirs.values():
        assert not path.exists()


def test_api_prune_status_filter_skips_corrupt_even_with_include_corrupt(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={
                "status": "failed",
                "older_than_days": 30,
                "include_corrupt": True,
                "dry_run": False,
            },
        )

    assert res.status_code == 200
    data = res.json()["data"]
    assert data["matched_count"] == 0
    assert data["deleted_count"] == 0
    assert set(data["corrupt_runs"]) == {
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }
    for path in dirs.values():
        assert path.exists()


def test_api_prune_include_corrupt_preserves_recent_corrupt_dirs(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    recent_ts = (now - timedelta(days=2)).timestamp()

    recent_missing = tmp_path / "artifacts" / "runs" / "run_20261219T000000Z_newmnf01"
    recent_missing.mkdir(parents=True, exist_ok=True)
    (recent_missing / "01_rules.png").write_bytes(b"recent-orphan")
    os.utime(recent_missing, (recent_ts, recent_ts))

    recent_malformed = tmp_path / "artifacts" / "runs" / "run_20261219T010000Z_newbad02"
    recent_malformed.mkdir(parents=True, exist_ok=True)
    (recent_malformed / "manifest.json").write_text("{broken-json", encoding="utf-8")
    os.utime(recent_malformed, (recent_ts, recent_ts))

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={
                "older_than_days": 30,
                "include_corrupt": True,
                "dry_run": False,
            },
        )

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]

    assert data["matched_count"] == 0
    assert data["deleted_count"] == 0
    assert data["reclaimed_bytes"] == 0
    assert data["runs"] == []
    assert set(data["corrupt_runs"]) == {
        "run_20261219T000000Z_newmnf01",
        "run_20261219T010000Z_newbad02",
    }
    assert recent_missing.exists()
    assert recent_malformed.exists()