from pathlib import Path
from fastapi.testclient import TestClient

from backend.main import create_app


def test_health_and_frontend_root(tmp_path: Path) -> None:
    app = create_app(root_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["storage"] == "filesystem"

        root_res = client.get("/")
        assert root_res.status_code == 200
        assert "PAN CAT" in root_res.text