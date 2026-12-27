from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from typer.testing import CliRunner

from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus
from cli.commands.run import app

runner = CliRunner()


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
            payload=b"x" * 2048,
        ),
        "mid": _write_run(
            root_dir,
            run_id="run_20261205T000000Z_mid00002",
            started_at=now - timedelta(days=10),
            payload=b"y" * 1024,
        ),
        "recent": _write_run(
            root_dir,
            run_id="run_20261220T000000Z_rec00003",
            started_at=now - timedelta(hours=2),
            payload=b"z" * 512,
        ),
    }


def test_prune_runs_dry_run_keep_last_and_json(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)

    result = runner.invoke(
        app,
        ["prune-runs", "--keep-last", "1", "--dry-run", "--json", "--root", str(tmp_path)],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    assert payload["matched_count"] == 2
    assert payload["deleted_count"] == 0
    assert payload["reclaimed_bytes"] > 0
    assert {item["run_id"] for item in payload["runs"]} == {
        "run_20261101T000000Z_old00001",
        "run_20261205T000000Z_mid00002",
    }

    for path in dirs.values():
        assert path.exists()


def test_prune_runs_older_than_days_deletes_with_yes_and_json(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)

    result = runner.invoke(
        app,
        ["prune-runs", "--older-than-days", "30", "--yes", "--json", "--root", str(tmp_path)],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["dry_run"] is False
    assert payload["matched_count"] == 1
    assert payload["deleted_count"] == 1
    assert payload["runs"][0]["run_id"] == "run_20261101T000000Z_old00001"
    assert payload["runs"][0]["deleted"] is True

    assert not dirs["old"].exists()
    assert dirs["mid"].exists()
    assert dirs["recent"].exists()


def test_prune_runs_combined_keep_last_and_older_than_days(tmp_path: Path) -> None:
    dirs = _seed_runs(tmp_path)

    result = runner.invoke(
        app,
        [
            "prune-runs",
            "--keep-last",
            "1",
            "--older-than-days",
            "30",
            "--yes",
            "--json",
            "--root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 1
    assert payload["deleted_count"] == 1
    assert payload["runs"][0]["run_id"] == "run_20261101T000000Z_old00001"

    assert not dirs["old"].exists()
    assert dirs["mid"].exists()
    assert dirs["recent"].exists()


def test_prune_runs_status_filter_leaves_other_statuses_intact(tmp_path: Path) -> None:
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

    result = runner.invoke(
        app,
        [
            "prune-runs",
            "--status",
            "failed",
            "--older-than-days",
            "30",
            "--yes",
            "--json",
            "--root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 1
    assert payload["deleted_count"] == 1
    assert [item["run_id"] for item in payload["runs"]] == ["run_20261101T000000Z_fail0001"]

    assert not failed_old.exists()
    assert partial_old.exists()
    assert completed_old.exists()


def test_prune_runs_requires_retention_filter(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    result = runner.invoke(app, ["prune-runs", "--root", str(tmp_path)])
    assert result.exit_code == 1
    assert "Specify at least one retention filter" in result.stdout