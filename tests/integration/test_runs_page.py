from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import FRONTEND_DIR, create_app


def test_get_runs_serves_html_and_initializes_verification_panel(tmp_path: Path) -> None:
    runs_html = FRONTEND_DIR / "runs.html"
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.get("/runs")

    if not runs_html.exists():
        assert res.status_code == 404
        return

    assert res.status_code == 200
    assert "text/html" in res.headers.get("content-type", "")
    assert "run-verification-panel" in res.text
    assert "initRunVerificationPanel" in res.text


def test_get_runs_static_assets_match_mount(tmp_path: Path) -> None:
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        js_res = client.get("/assets/js/run_verify.js")
        css_res = client.get("/assets/css/run_verify.css")

    assert js_res.status_code == 200
    assert css_res.status_code == 200


def test_get_runs_includes_prune_drawer_and_api_wiring(tmp_path: Path) -> None:
    runs_html = FRONTEND_DIR / "runs.html"
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.get("/runs")

    if not runs_html.exists():
        assert res.status_code == 404
        return

    assert res.status_code == 200
    body = res.text

    expected_tokens = [
        'id="open-prune-drawer-btn"',
        'id="prune-drawer"',
        'id="close-prune-drawer-btn"',
        'id="prune-keep-last"',
        'id="prune-older-than-days"',
        'id="prune-status"',
        'id="prune-include-corrupt"',
        'id="prune-corrupt-notice"',
        'id="prune-dry-run-btn"',
        'id="prune-execute-btn"',
        'id="prune-results-tbody"',
        "/api/runs/prune",
        "include_corrupt:",
        "report.corrupt_runs",
        "dry_run: dryRun",
        "submitPrune(false)",
    ]
    missing = [token for token in expected_tokens if token not in body]
    assert not missing, f"Missing expected prune UI wiring in frontend/runs.html: {missing}"


def test_get_runs_prune_drawer_corrupt_wiring(tmp_path: Path) -> None:
    runs_html = FRONTEND_DIR / "runs.html"
    app = create_app(root_dir=tmp_path)

    with TestClient(app) as client:
        res = client.get("/runs")

    if not runs_html.exists():
        assert res.status_code == 404
        return

    assert res.status_code == 200
    body = res.text

    corrupt_tokens = [
        'type="checkbox"',
        'id="prune-include-corrupt"',
        'id="prune-corrupt-notice"',
        "include_corrupt:",
        "report.corrupt_runs",
        "corrupt",
    ]
    missing = [token for token in corrupt_tokens if token not in body]
    assert not missing, f"Missing corrupt_runs / include_corrupt drawer wiring: {missing}"