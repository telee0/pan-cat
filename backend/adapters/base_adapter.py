from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.models.device import Device
from backend.models.session import NavigationRequest


class BaseDeviceAdapter(ABC):
    """Vendor-neutral interface between the collection engine and device UIs."""

    vendor: str = "generic"
    family: str = "generic"

    @abstractmethod
    async def connect(self, session: Any, device: Device) -> None:
        raise NotImplementedError

    @abstractmethod
    async def authenticate(self, session: Any, credentials: dict[str, str]) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def is_session_expired(self, session: Any) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def navigate(self, session: Any, request: NavigationRequest) -> str:
        raise NotImplementedError

    @abstractmethod
    async def inspect(self, session: Any, target: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def capture(self, session: Any, target: dict[str, Any]) -> bytes:
        raise NotImplementedError

    @abstractmethod
    async def disconnect(self, session: Any) -> None:
        raise NotImplementedError