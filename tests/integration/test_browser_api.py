from pathlib import Path
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models.session import LoginTestResult


def test_browser_sessions_and_login_test_route(tmp_path: Path, monkeypatch) -> None:
    app = create_app(root_dir=tmp_path)

    async def fake_test_login(device_id: str, options=None):
        return LoginTestResult(
            device_id=device_id,
            session_id="SES-TEST01",
            authenticated=True,
            current_url="https://10.0.0.1:443/php/frameset.php",
            message="Authenticated to PAN-OS Web UI.",
        )

    monkeypatch.setattr(app.state.browser_service, "test_login", fake_test_login)

    with TestClient(app) as client:
        sessions_res = client.get("/api/browser/sessions")
        assert sessions_res.status_code == 200
        assert sessions_res.json()["data"] == []

        login_res = client.post("/api/browser/devices/FW-001/login-test")
        assert login_res.status_code == 200
        assert login_res.json()["data"]["authenticated"] is True