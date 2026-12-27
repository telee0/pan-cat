from pathlib import Path
from fastapi.testclient import TestClient

from backend.main import create_app


def test_devices_api_lifecycle(tmp_path: Path) -> None:
    app = create_app(root_dir=tmp_path)
    app.state.device_service.tcp_probe = lambda h, p, t: None

    with TestClient(app) as client:
        create_res = client.post(
            "/api/devices",
            json={
                "device_id": "FW-001",
                "name": "Firewall-Lab-01",
                "management_address": "10.0.0.1",
                "credential_ref": "env:PAN_FW_001_PASS",
            },
        )
        assert create_res.status_code == 201
        assert create_res.json()["data"]["device_id"] == "FW-001"

        list_res = client.get("/api/devices")
        assert len(list_res.json()["data"]) == 1

        test_res = client.post("/api/devices/FW-001/test")
        assert test_res.status_code == 200
        assert test_res.json()["data"]["reachable"] is True

        del_res = client.delete("/api/devices/FW-001")
        assert del_res.status_code == 200