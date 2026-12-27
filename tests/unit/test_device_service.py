from pathlib import Path
import pytest

from backend.models.device import DeviceCreate, DeviceUpdate
from backend.models.responses import AppError, NotFoundError
from backend.security.credential_manager import CredentialManager
from backend.services.device_service import DeviceService


def test_device_crud_and_conflict(tmp_path: Path) -> None:
    svc = DeviceService(root_dir=tmp_path, tcp_probe=lambda h, p, t: None)
    payload = DeviceCreate(
        device_id="FW-001",
        name="Firewall-Lab-01",
        management_address="192.168.10.10",
        credential_ref="env:PAN_FW_001_PASS",
    )
    created = svc.create_device(payload)
    assert created.profile_id == "panos-webui"

    with pytest.raises(AppError) as exc:
        svc.create_device(payload)
    assert exc.value.code == "CONFLICT"

    updated = svc.update_device("FW-001", DeviceUpdate(enabled=False))
    assert updated.enabled is False
    assert updated.status.value == "disabled"

    test_res = svc.test_connectivity("FW-001")
    assert test_res.reachable is False

    svc.delete_device("FW-001")
    with pytest.raises(NotFoundError):
        svc.get_device("FW-001")


def test_env_credential_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAN_TEST_SECRET", "s3cr3t")
    mgr = CredentialManager(tmp_path / "credentials")
    assert mgr.has_reference("env:PAN_TEST_SECRET") is True
    assert mgr.resolve("env:PAN_TEST_SECRET")["secret"] == "s3cr3t"