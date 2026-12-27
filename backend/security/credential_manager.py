from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.models.responses import NotFoundError, StorageError, ValidationError
from backend.utils.identifiers import validate_identifier
from backend.utils.validation import resolve_safe_path

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment]


class CredentialManager:
    """Resolves credential references without storing plaintext secrets in device inventory.

    Supported formats:
- env:<VAR_NAME>  -> reads secret from process environment
- <ref_id>        -> encrypted file under config/credentials/<ref_id>.enc
    """

    ENV_KEY_VAR = "PAN_CAT_CRED_KEY"

    def __init__(self, credentials_dir: Path) -> None:
        self.credentials_dir = credentials_dir.resolve()

    def _get_fernet(self) -> Fernet:
        if Fernet is None:
            raise StorageError(
                "Encrypted credential storage requires the 'cryptography' package."
            )
        key = os.environ.get(self.ENV_KEY_VAR)
        if not key:
            self.credentials_dir.mkdir(parents=True, exist_ok=True)
            key_file = self.credentials_dir / ".key"
            if key_file.exists():
                key = key_file.read_text(encoding="utf-8").strip()
            else:
                key = Fernet.generate_key().decode("utf-8")
                fd = os.open(str(key_file), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(key)
        return Fernet(key.encode("utf-8"))

    def list_file_credentials(self) -> list[str]:
        if not self.credentials_dir.exists():
            return []
        return sorted(
            p.stem for p in self.credentials_dir.glob("*.enc") if p.is_file()
        )

    def list_file_credential_metadata(self) -> list[dict[str, Any]]:
        if not self.credentials_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(self.credentials_dir.glob("*.enc")):
            if not path.is_file():
                continue
            stat = path.stat()
            created_ts = getattr(stat, "st_birthtime", stat.st_ctime)
            updated_ts = stat.st_mtime
            items.append(
                {
                    "ref_id": path.stem,
                    "created_at": datetime.fromtimestamp(created_ts, tz=timezone.utc).isoformat(),
                    "updated_at": datetime.fromtimestamp(updated_ts, tz=timezone.utc).isoformat(),
                }
            )
        return items

    def set_file_credential(self, ref_id: str, username: str, secret: str) -> str:
        clean_id = validate_identifier(ref_id)
        target = resolve_safe_path(self.credentials_dir, f"{clean_id}.enc")
        target.parent.mkdir(parents=True, exist_ok=True)
        fernet = self._get_fernet()
        payload = json.dumps({"username": username, "secret": secret}).encode("utf-8")
        token = fernet.encrypt(payload)
        target.write_bytes(token)
        os.chmod(target, 0o600)
        return clean_id

    def save_file_credential(self, ref_id: str, username: str, secret: str) -> str:
        return self.set_file_credential(ref_id=ref_id, username=username, secret=secret)

    def delete_file_credential(self, ref_id: str) -> str:
        clean_id = validate_identifier(ref_id)
        target = resolve_safe_path(self.credentials_dir, f"{clean_id}.enc")
        if not target.is_file():
            raise NotFoundError(
                f"Credential reference '{ref_id}' not found.",
                context={"credential_ref": ref_id},
            )
        target.unlink()
        return clean_id

    def has_reference(self, credential_ref: str) -> bool:
        if not credential_ref:
            return False
        if credential_ref.startswith("env:"):
            var_name = credential_ref[4:].strip()
            return bool(var_name and os.environ.get(var_name))
        try:
            clean_id = validate_identifier(credential_ref)
            return resolve_safe_path(self.credentials_dir, f"{clean_id}.enc").is_file()
        except (ValidationError, ValueError):
            return False

    def resolve(self, credential_ref: str) -> dict[str, str]:
        if not credential_ref or not credential_ref.strip():
            raise ValidationError("Credential reference cannot be empty.")

        if credential_ref.startswith("env:"):
            var_name = credential_ref[4:].strip()
            if not var_name:
                raise ValidationError("Invalid environment credential reference.")
            secret = os.environ.get(var_name)
            if secret is None:
                raise NotFoundError(
                    f"Environment credential '{var_name}' is not set.",
                    context={"credential_ref": credential_ref},
                )
            return {"username": "", "secret": secret}

        clean_id = validate_identifier(credential_ref)
        target = resolve_safe_path(self.credentials_dir, f"{clean_id}.enc")
        if not target.is_file():
            raise NotFoundError(
                f"Credential reference '{credential_ref}' not found.",
                context={"credential_ref": credential_ref},
            )
        fernet = self._get_fernet()
        try:
            raw = fernet.decrypt(target.read_bytes())
            data = json.loads(raw.decode("utf-8"))
        except (InvalidToken, json.JSONDecodeError, OSError) as exc:
            raise StorageError(
                "Unable to decrypt credential reference.",
                context={"credential_ref": credential_ref, "error": str(exc)},
            ) from exc
        return {
            "username": str(data.get("username", "")),
            "secret": str(data.get("secret", "")),
        }