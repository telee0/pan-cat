from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from typer.testing import CliRunner

from backend.models.audit_run import (
    AuditRunManifest,
    RunStatus,
    RunTargetResult,
    TargetCaptureStatus,
)
from backend.models.discovery import LocatorStrategy
from cli.commands.run import app

runner = CliRunner()


def _write_run(
    root_dir: Path,
    *,
    run_id: str,
    status: RunStatus,
    started_at: datetime,
    device_id: str = "FW-5580-CORE",
    group_id: str = "pa-5580-audit",
) -> Path:
    run_dir = root_dir / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    results = [
        RunTargetResult(
            target_id="t-rules",
            label="security-rules",
            route_url="https://10.0.0.1/php/ztp_gate.php#policies",
            capture_mode="element",
            status=(
                TargetCaptureStatus.FALLBACK_USED
                if status == RunStatus.PARTIAL
                else (
                    TargetCaptureStatus.FAILED
                    if status == RunStatus.FAILED
                    else TargetCaptureStatus.CAPTURED
                )
            ),
            used_strategy=LocatorStrategy.CSS if status != RunStatus.FAILED else None,
            used_locator_value="#rules-grid-v2" if status != RunStatus.FAILED else None,
            artifact_filename="01_security-rules_t-rules.png" if status != RunStatus.FAILED else None,
            sha256="a" * 64 if status != RunStatus.FAILED else None,
            duration_ms=240,
            error="Locator timeout" if status == RunStatus.FAILED else None,
        )
    ]

    manifest = AuditRunManifest(
        run_id=run_id,
        device_id=device_id,
        group_id=group_id,
        family="PA-5580",
        panos_minor="11.1",
        status=status,
        started_at=started_at,
        completed_at=started_at + timedelta(seconds=3),
        session_id="sess-1",
        total_targets=1,
        captured_count=1 if status == RunStatus.COMPLETED else 0,
        fallback_count=1 if status == RunStatus.PARTIAL else 0,
        failed_count=1 if status == RunStatus.FAILED else 0,
        results=results,
    )
    (run_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return run_dir


def _seed_runs(root_dir: Path) -> None:
    base = datetime(2026, 12, 20, 14, 0, 0, tzinfo=timezone.utc)
    _write_run(
        root_dir,
        run_id="run_20261220T140000Z_comp0001",
        status=RunStatus.COMPLETED,
        started_at=base,
    )
    _write_run(
        root_dir,
        run_id="run_20261220T140500Z_part0002",
        status=RunStatus.PARTIAL,
        started_at=base + timedelta(minutes=5),
    )
    _write_run(
        root_dir,
        run_id="run_20261220T141000Z_fail0003",
        status=RunStatus.FAILED,
        started_at=base + timedelta(minutes=10),
    )


def test_list_runs_all_and_json(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    result = runner.invoke(app, ["list-runs", "--root", str(tmp_path), "--json"])
    assert result.exit_code == 0, result.stdout

    rows = json.loads(result.stdout)
    assert len(rows) == 3
    # Sorted descending by run_id/manifest path
    assert [r["run_id"] for r in rows] == [
        "run_20261220T141000Z_fail0003",
        "run_20261220T140500Z_part0002",
        "run_20261220T140000Z_comp0001",
    ]


def test_list_runs_status_filter_and_limit(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    partial_res = runner.invoke(
        app,
        ["list-runs", "--status", "partial", "--root", str(tmp_path), "--json"],
    )
    assert partial_res.exit_code == 0, partial_res.stdout
    partial_rows = json.loads(partial_res.stdout)
    assert [r["run_id"] for r in partial_rows] == ["run_20261220T140500Z_part0002"]

    limited_res = runner.invoke(
        app,
        ["list-runs", "--limit", "2", "--root", str(tmp_path), "--json"],
    )
    assert limited_res.exit_code == 0, limited_res.stdout
    assert len(json.loads(limited_res.stdout)) == 2


def test_list_runs_table_output(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    result = runner.invoke(app, ["list-runs", "--status", "failed", "--root", str(tmp_path)])
    assert result.exit_code == 0, result.stdout
    assert "run_2" in result.stdout
    assert "failed" in result.stdout


def test_show_run_table_and_json(tmp_path: Path) -> None:
    _seed_runs(tmp_path)
    run_id = "run_20261220T140500Z_part0002"

    table_res = runner.invoke(app, ["show-run", run_id, "--root", str(tmp_path)])
    assert table_res.exit_code == 0, table_res.stdout
    assert run_id in table_res.stdout
    assert "01_securi" in table_res.stdout
    assert "fallback_" in table_res.stdout

    json_res = runner.invoke(app, ["show-run", run_id, "--root", str(tmp_path), "--json"])
    assert json_res.exit_code == 0, json_res.stdout
    payload = json.loads(json_res.stdout)
    assert payload["run_id"] == run_id
    assert payload["status"] == "partial"
    assert payload["results"][0]["used_locator_value"] == "#rules-grid-v2"


def test_show_run_missing_id_exits_nonzero(tmp_path: Path) -> None:
    _seed_runs(tmp_path)

    result = runner.invoke(app, ["show-run", "run_does_not_exist", "--root", str(tmp_path)])
    assert result.exit_code == 1
    assert "Unable to load run" in result.stdout