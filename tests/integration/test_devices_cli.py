from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from cli.main import app

runner = CliRunner()


def _write_minimal_config(root_dir: Path) -> None:
    cfg_dir = root_dir / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "app.json").write_text(
        json.dumps(
            {
                "runtime": {"max_browser_sessions": 2},
                "logging": {"level": "INFO", "file": "logs/pan-cat.log"},
            }
        ),
        encoding="utf-8",
    )


def test_device_cli_add_list_show_remove_json(tmp_path: Path) -> None:
    _write_minimal_config(tmp_path)
    root_arg = ["--root-dir", str(tmp_path)]

    res = runner.invoke(app, ["device", "list", "--output", "json", *root_arg])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["success"] is True
    assert payload["data"] == []

    res = runner.invoke(
        app,
        [
            "device",
            "add",
            "--id",
            "FW-LAB-01",
            "--name",
            "Lab PA-440",
            "--address",
            "10.0.0.1",
            "--profile",
            "panos-11",
            "--credential-ref",
            "env:PAN_USER:PAN_PASS",
            "--output",
            "json",
            *root_arg,
        ],
    )
    assert res.exit_code == 0, res.output
    added = json.loads(res.output)
    assert added["success"] is True
    assert added["data"]["device_id"] == "FW-LAB-01"
    assert "password" not in json.dumps(added).lower()

    res = runner.invoke(app, ["device", "show", "FW-LAB-01", "--output", "json", *root_arg])
    assert res.exit_code == 0, res.output
    shown = json.loads(res.output)
    assert shown["data"]["management_address"] == "10.0.0.1"

    res = runner.invoke(app, ["device", "remove", "FW-LAB-01", "--output", "json", *root_arg])
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["success"] is True

    res = runner.invoke(app, ["device", "show", "FW-LAB-01", "--output", "json", *root_arg])
    assert res.exit_code != 0
    err_payload = json.loads(res.output)
    assert err_payload["success"] is False


def test_device_cli_rejects_duplicate_device_id(tmp_path: Path) -> None:
    _write_minimal_config(tmp_path)
    root_arg = ["--root-dir", str(tmp_path)]
    args = [
        "device",
        "add",
        "--id",
        "FW-DUP",
        "--name",
        "Dup FW",
        "--address",
        "10.0.0.2",
        "--profile",
        "panos-11",
        "--credential-ref",
        "env:PAN_USER:PAN_PASS",
        "--output",
        "json",
        *root_arg,
    ]
    assert runner.invoke(app, args).exit_code == 0
    dup = runner.invoke(app, args)
    assert dup.exit_code != 0
    assert json.loads(dup.output)["success"] is False