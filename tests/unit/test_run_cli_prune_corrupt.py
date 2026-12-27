from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from typer.testing import CliRunner

from backend.models.audit_run import AuditRunManifest, RunStatus, RunTargetResult, TargetCaptureStatus
from cli.commands.run import app

runner = CliRunner()


def _write_valid_run(
    root_dir: Path,
    *,
    run_id: str,
    started_at: datetime,
    status: RunStatus = RunStatus.COMPLETED,
) -> Path:
    run_dir = root_dir / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    artifact_name = "01_rules.png"
    (run_dir / artifact_name).write_bytes(b"\x89PNG\r\n\x1a\nevidence")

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


def _seed_valid_and_corrupt_runs(root_dir: Path) -> dict[str, Path]:
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(days=45)).timestamp()

    valid_old = _write_valid_run(
        root_dir,
        run_id="run_20261101T000000Z_valid001",
        started_at=now - timedelta(days=45),
        status=RunStatus.COMPLETED,
    )

    missing_manifest = root_dir / "artifacts" / "runs" / "run_20261101T010000Z_nomnf002"
    missing_manifest.mkdir(parents=True, exist_ok=True)
    (missing_manifest / "01_rules.png").write_bytes(b"orphan-bytes")
    os.utime(missing_manifest, (old_ts, old_ts))

    malformed_manifest = root_dir / "artifacts" / "runs" / "run_20261101T020000Z_badjs003"
    malformed_manifest.mkdir(parents=True, exist_ok=True)
    (malformed_manifest / "manifest.json").write_text("{not-valid-json", encoding="utf-8")
    os.utime(malformed_manifest, (old_ts, old_ts))

    return {
        "valid_old": valid_old,
        "missing_manifest": missing_manifest,
        "malformed_manifest": malformed_manifest,
    }


def test_cli_prune_corrupt_default_false_reports_without_deleting(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)

    result = runner.invoke(
        app,
        ["prune-runs", "--older-than-days", "30", "--yes", "--json", "--root", str(tmp_path)],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 1
    assert payload["deleted_count"] == 1
    assert [item["run_id"] for item in payload["runs"]] == ["run_20261101T000000Z_valid001"]
    assert set(payload["corrupt_runs"]) == {
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }

    assert not dirs["valid_old"].exists()
    assert dirs["missing_manifest"].exists()
    assert dirs["malformed_manifest"].exists()


def test_cli_prune_include_corrupt_true_deletes_corrupt_dirs(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)

    result = runner.invoke(
        app,
        [
            "prune-runs",
            "--older-than-days",
            "30",
            "--include-corrupt",
            "--yes",
            "--json",
            "--root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 3
    assert payload["deleted_count"] == 3
    assert {item["run_id"] for item in payload["runs"]} == {
        "run_20261101T000000Z_valid001",
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }

    for path in dirs.values():
        assert not path.exists()


def test_cli_prune_status_filter_skips_corrupt_even_with_include_corrupt(tmp_path: Path) -> None:
    dirs = _seed_valid_and_corrupt_runs(tmp_path)

    result = runner.invoke(
        app,
        [
            "prune-runs",
            "--status",
            "failed",
            "--older-than-days",
            "30",
            "--include-corrupt",
            "--yes",
            "--json",
            "--root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 0
    assert payload["deleted_count"] == 0
    assert set(payload["corrupt_runs"]) == {
        "run_20261101T010000Z_nomnf002",
        "run_20261101T020000Z_badjs003",
    }

    for path in dirs.values():
        assert path.exists()


def test_cli_prune_include_corrupt_preserves_recent_corrupt_dirs(tmp_path: Path) -> None:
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

    result = runner.invoke(
        app,
        [
            "prune-runs",
            "--older-than-days",
            "30",
            "--include-corrupt",
            "--yes",
            "--json",
            "--root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.stdout

    payload = json.loads(result.stdout)
    assert payload["matched_count"] == 0
    assert payload["deleted_count"] == 0
    assert payload["reclaimed_bytes"] == 0
    assert payload["runs"] == []
    assert set(payload["corrupt_runs"]) == {
        "run_20261219T000000Z_newmnf01",
        "run_20261219T010000Z_newbad02",
    }
    assert recent_missing.exists()
    assert recent_malformed.exists()