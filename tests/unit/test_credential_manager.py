from __future__ import annotations

import inspect
import json
from pathlib import Path

from cryptography.fernet import Fernet
import pytest

from backend.models.responses import NotFoundError, ValidationError
from backend.security.credential_manager import CredentialManager


def _make_manager(tmp_path: Path) -> CredentialManager:
    creds_dir = tmp_path / "config" / "credentials"
    creds_dir.mkdir(parents=True, exist_ok=True)
    return CredentialManager(creds_dir)


def _call_set_file_credential(
    mgr: CredentialManager,
    *,
    cred_id: str,
    username: str,
    secret: str,
) -> str:
    params = list(inspect.signature(mgr.set_file_credential).parameters.values())
    names = [p.name for p in params]
    kwargs: dict[str, object] = {}

    for candidate in ("credential_id", "name", "cred_id", "ref_id", "key"):
        if candidate in names:
            kwargs[candidate] = cred_id
            break

    if "secret" in names:
        kwargs["secret"] = secret
    elif "password" in names:
        kwargs["password"] = secret
    elif "value" in names:
        kwargs["value"] = secret

    if "username" in names:
        kwargs["username"] = username
    elif "user" in names:
        kwargs["user"] = username

    result = mgr.set_file_credential(**kwargs)
    return result if isinstance(result, str) and result else cred_id


def test_env_credential_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PAN_LAB_SECRET", "s3cr3t-pass")

    mgr = _make_manager(tmp_path)
    assert mgr.has_reference("env:PAN_LAB_SECRET") is True

    resolved = mgr.resolve("env:PAN_LAB_SECRET")
    assert isinstance(resolved, dict)
    assert resolved["secret"] == "s3cr3t-pass"


def test_env_credential_missing_var_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PAN_MISSING_SECRET", raising=False)

    mgr = _make_manager(tmp_path)
    with pytest.raises(NotFoundError):
        mgr.resolve("env:PAN_MISSING_SECRET")


def test_empty_credential_ref_raises_validation_error(tmp_path: Path) -> None:
    mgr = _make_manager(tmp_path)
    with pytest.raises(ValidationError):
        mgr.resolve("   ")


def test_invalid_credential_id_raises_value_error(tmp_path: Path) -> None:
    mgr = _make_manager(tmp_path)
    with pytest.raises(ValueError):
        mgr.resolve("vault:secret/data/fw")


def test_missing_stored_credential_raises_not_found(tmp_path: Path) -> None:
    mgr = _make_manager(tmp_path)
    assert mgr.has_reference("fw-lab-missing") is False
    with pytest.raises(NotFoundError):
        mgr.resolve("fw-lab-missing")


def test_encrypted_file_store_round_trip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv(CredentialManager.ENV_KEY_VAR, key)

    mgr = _make_manager(tmp_path)
    cred_id = "fw-lab-01"
    secret = "SuperSecretToken!123"
    ref = _call_set_file_credential(mgr, cred_id=cred_id, username="svc-audit", secret=secret)

    assert mgr.has_reference(ref) is True
    resolved = mgr.resolve(ref)
    assert isinstance(resolved, dict)
    assert resolved["secret"] == secret
    if "username" in resolved:
        assert resolved["username"] == "svc-audit"

    creds_dir = tmp_path / "config" / "credentials"
    blob_text = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore") for p in creds_dir.rglob("*") if p.is_file()
    )
    assert secret not in blob_text


def test_encrypted_file_tampered_payload_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv(CredentialManager.ENV_KEY_VAR, key)

    mgr = _make_manager(tmp_path)
    ref = _call_set_file_credential(mgr, cred_id="fw-lab-02", username="admin", secret="pw-1")

    creds_dir = tmp_path / "config" / "credentials"
    files = [p for p in creds_dir.rglob("*") if p.is_file()]
    assert files, "Expected at least one encrypted credential file on disk"

    target = files[0]
    if target.suffix == ".json":
        payload = json.loads(target.read_text(encoding="utf-8"))
        mutated = False
        for k, val in list(payload.items()):
            if isinstance(val, str) and len(val) > 4:
                payload[k] = ("A" if val[0] != "A" else "B") + val[1:]
                mutated = True
                break
        if mutated:
            target.write_text(json.dumps(payload), encoding="utf-8")
        else:
            raw = bytearray(target.read_bytes())
            raw[-1] ^= 0xFF
            target.write_bytes(bytes(raw))
    else:
        raw = bytearray(target.read_bytes())
        raw[-1] ^= 0xFF
        target.write_bytes(bytes(raw))

    with pytest.raises((ValidationError, ValueError, Exception)):
        mgr.resolve(ref)