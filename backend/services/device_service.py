from __future__ import annotations

import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.models.device import (
    ConnectivityTestResult,
    Device,
    DeviceCreate,
    DeviceStatus,
    DeviceUpdate,
)
from backend.models.responses import AppError, NotFoundError, ValidationError
from backend.security.credential_manager import CredentialManager
from backend.storage.device_store import DeviceStore
from backend.storage.file_store import FileStore
from backend.storage.json_store import JsonStore
from backend.utils.identifiers import validate_identifier
from backend.utils.logging import get_logger

SocketProbe = Callable[[str, int, float], None]


def default_tcp_probe(host: str, port: int, timeout_s: float) -> None:
    with socket.create_connection((host, port), timeout=timeout_s):
        return


class DeviceService:
    def __init__(
        self,
        root_dir: Path | None = None,
        *,
        tcp_probe: SocketProbe = default_tcp_probe,
    ) -> None:
        self.root_dir = (root_dir or Path(".")).resolve()
        self.file_store = FileStore(self.root_dir)
        self.json_store = JsonStore(self.root_dir)
        self.device_store = DeviceStore(self.json_store)
        self.credential_manager = CredentialManager(self.root_dir / "config/credentials")
        self.tcp_probe = tcp_probe
        self.logger = get_logger("device_service")

    def list_devices(self) -> list[Device]:
        return self.device_store.list_devices()

    def get_device(self, device_id: str) -> Device:
        clean_id = self._validate_id(device_id)
        for device in self.device_store.list_devices():
            if device.device_id == clean_id:
                return device
        raise NotFoundError(f"Device '{clean_id}' not found.", context={"device_id": clean_id})

    def create_device(self, payload: DeviceCreate) -> Device:
        clean_id = self._validate_id(payload.device_id)
        devices = self.device_store.list_devices()
        if any(d.device_id == clean_id for d in devices):
            raise AppError(
                "CONFLICT",
                f"Device '{clean_id}' already exists.",
                status_code=409,
                context={"device_id": clean_id},
            )

        now = datetime.now(timezone.utc)
        device = Device(
            **payload.model_dump(exclude={"device_id"}),
            device_id=clean_id,
            status=DeviceStatus.UNKNOWN if payload.enabled else DeviceStatus.DISABLED,
            created_at=now,
            updated_at=now,
        )
        devices.append(device)
        self.device_store.save_devices(devices)
        self.logger.info("Device registered", extra={"context": {"device_id": clean_id}})
        return device

    def update_device(self, device_id: str, patch: DeviceUpdate) -> Device:
        clean_id = self._validate_id(device_id)
        devices = self.device_store.list_devices()
        for idx, existing in enumerate(devices):
            if existing.device_id == clean_id:
                updates = patch.model_dump(exclude_unset=True)
                merged = existing.model_dump()
                merged.update(updates)
                merged["updated_at"] = datetime.now(timezone.utc)
                if merged.get("enabled") is False:
                    merged["status"] = DeviceStatus.DISABLED
                elif existing.status == DeviceStatus.DISABLED:
                    merged["status"] = DeviceStatus.UNKNOWN
                updated = Device.model_validate(merged)
                devices[idx] = updated
                self.device_store.save_devices(devices)
                self.logger.info("Device updated", extra={"context": {"device_id": clean_id}})
                return updated
        raise NotFoundError(f"Device '{clean_id}' not found.", context={"device_id": clean_id})

    def delete_device(self, device_id: str) -> dict[str, Any]:
        clean_id = self._validate_id(device_id)
        devices = self.device_store.list_devices()
        remaining = [d for d in devices if d.device_id != clean_id]
        if len(remaining) == len(devices):
            raise NotFoundError(f"Device '{clean_id}' not found.", context={"device_id": clean_id})
        self.device_store.save_devices(remaining)
        self.logger.info("Device removed", extra={"context": {"device_id": clean_id}})
        return {"deleted": True, "device_id": clean_id}

    def list_device_targets(self, device_id: str) -> list[dict[str, Any]]:
        device = self.get_device(device_id)
        # Phase 2 stub: target definitions are persisted in Phase 4/5.
        return [] if device else []

    def test_connectivity(self, device_id: str, timeout_s: float = 3.0) -> ConnectivityTestResult:
        clean_id = self._validate_id(device_id)
        devices = self.device_store.list_devices()
        target_idx = next((i for i, d in enumerate(devices) if d.device_id == clean_id), None)
        if target_idx is None:
            raise NotFoundError(f"Device '{clean_id}' not found.", context={"device_id": clean_id})

        device = devices[target_idx]
        cred_present = self.credential_manager.has_reference(device.credential_ref)
        checked_at = datetime.now(timezone.utc)

        if not device.enabled:
            device.status = DeviceStatus.DISABLED
            device.last_checked_at = checked_at
            device.last_error = "Device is disabled."
            devices[target_idx] = device
            self.device_store.save_devices(devices)
            return ConnectivityTestResult(
                device_id=clean_id,
                reachable=False,
                status=DeviceStatus.DISABLED,
                credential_ref_present=cred_present,
                message="Device is disabled.",
                checked_at=checked_at,
            )

        start = time.perf_counter()
        try:
            self.tcp_probe(device.management_address, device.management_port, timeout_s)
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            device.status = DeviceStatus.ONLINE
            device.last_checked_at = checked_at
            device.last_error = None
            devices[target_idx] = device
            self.device_store.save_devices(devices)
            return ConnectivityTestResult(
                device_id=clean_id,
                reachable=True,
                status=DeviceStatus.ONLINE,
                latency_ms=latency_ms,
                credential_ref_present=cred_present,
                message="TCP management endpoint reachable.",
                checked_at=checked_at,
            )
        except OSError as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            device.status = DeviceStatus.UNREACHABLE
            device.last_checked_at = checked_at
            device.last_error = str(exc)
            devices[target_idx] = device
            self.device_store.save_devices(devices)
            return ConnectivityTestResult(
                device_id=clean_id,
                reachable=False,
                status=DeviceStatus.UNREACHABLE,
                latency_ms=latency_ms,
                credential_ref_present=cred_present,
                message=f"Unable to reach {device.management_address}:{device.management_port}.",
                checked_at=checked_at,
            )

    @staticmethod
    def _validate_id(device_id: str) -> str:
        try:
            return validate_identifier(device_id)
        except ValueError as exc:
            raise ValidationError(str(exc), context={"device_id": device_id}) from exc