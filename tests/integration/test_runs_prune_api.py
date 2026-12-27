from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus


def _write_run(
    root_dir: Path,
    *,
    run_id: str,
    started_at: datetime,
    status: RunStatus = RunStatus.COMPLETED,
    payload: bytes = b"\x89PNG\r\n\x1a\nevidence-bytes",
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


def _seed_runs(root_dir: Path) -> dict[str, Path]:
    now = datetime.now(timezone.utc)
    return {
        "old": _write_run(
            root_dir,
            run_id="run_20261101T000000Z_old00001",
            started_at=now - timedelta(days=45),
            status=RunStatus.COMPLETED,
            payload=b"x" * 2048,
        ),
        "mid": _write_run(
            root_dir,
            run_id="run_20261205T000000Z_mid00002",
            started_at=now - timedelta(days=10),
            status=RunStatus.PARTIAL,
            payload=b"y" * 1024,
        ),
        "recent": _write_run(
            root_dir,
            run_id="run_20261220T000000Z_rec00003",
            started_at=now - timedelta(hours=2),
            status=RunStatus.FAILED,
            payload=b"z" * 512,
        ),
    }


def test_post_runs_prune_dry_run_default(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post("/api/runs/prune", json={"keep_last": 1})

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True

    data = body["data"]
    assert data["dry_run"] is True
    assert data["matched_count"] == 2
    assert data["deleted_count"] == 0
    assert data["reclaimed_bytes"] > 0
    assert all(item["deleted"] is False for item in data["runs"])

    for path in dirs.values():
        assert path.exists()


def test_post_runs_prune_deletes_when_dry_run_false(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={"older_than_days": 30, "dry_run": False},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True

    data = body["data"]
    assert data["dry_run"] is False
    assert data["matched_count"] == 1
    assert data["deleted_count"] == 1
    assert data["reclaimed_bytes"] >= 2048
    assert [item["run_id"] for item in data["runs"]] == ["run_20261101T000000Z_old00001"]
    assert data["runs"][0]["deleted"] is True

    assert not dirs["old"].exists()
    assert dirs["mid"].exists()
    assert dirs["recent"].exists()


def test_post_runs_prune_status_filter_leaves_other_statuses_intact(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    old_ts = now - timedelta(days=45)

    failed_old = _write_run(
        tmp_path,
        run_id="run_20261101T000000Z_fail0001",
        started_at=old_ts,
        status=RunStatus.FAILED,
    )
    partial_old = _write_run(
        tmp_path,
        run_id="run_20261101T010000Z_part0002",
        started_at=old_ts,
        status=RunStatus.PARTIAL,
    )
    completed_old = _write_run(
        tmp_path,
        run_id="run_20261101T020000Z_comp0003",
        started_at=old_ts,
        status=RunStatus.COMPLETED,
    )

    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.post(
            "/api/runs/prune",
            json={
                "status": "failed",
                "older_than_days": 30,
                "dry_run": False,
            },
        )

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True

    data = body["data"]
    assert data["matched_count"] == 1
    assert data["deleted_count"] == 1
    assert [item["run_id"] for item in data["runs"]] == ["run_20261101T000000Z_fail0001"]

    assert not failed_old.exists()
    assert partial_old.exists()
    assert completed_old.exists()


def test_post_runs_prune_missing_retention_filter_returns_error(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.post("/api/runs/prune", json={"dry_run": False})

    assert res.status_code in (400, 422)
    body = res.json()
    assert body["success"] is False
    assert "retention filter" in body["error"]["message"].lower()

    for path in dirs.values():
        assert path.exists()