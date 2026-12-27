import json
from pathlib import Path
from typer.testing import CliRunner

from cli.main import app

runner = CliRunner()


def test_cli_health_json(tmp_path: Path) -> None:
    result = runner.invoke(app, ["health", "--root-dir", str(tmp_path), "--output", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["success"] is True
    assert payload["data"]["status"] == "ok"