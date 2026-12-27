from __future__ import annotations

from pathlib import Path

from backend.models.device import Device
from backend.storage.json_store import JsonStore


class DeviceStore:
    DEVICES_REL_PATH = Path("config/devices.json")

    def __init__(self, json_store: JsonStore) -> None:
        self.json_store = json_store

    def list_devices(self) -> list[Device]:
        raw = self.json_store.read_json(self.DEVICES_REL_PATH, default={"devices": []})
        items = raw.get("devices", []) if isinstance(raw, dict) else []
        return [Device.model_validate(item) for item in items]

    def save_devices(self, devices: list[Device]) -> None:
        payload = {"devices": [d.model_dump(mode="json") for d in devices]}
        self.json_store.write_json_atomic(self.DEVICES_REL_PATH, payload)