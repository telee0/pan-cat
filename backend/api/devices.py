from __future__ import annotations

from fastapi import APIRouter, Request

from backend.models.device import (
    ConnectivityTestResult,
    Device,
    DeviceCreate,
    DeviceUpdate,
)
from backend.models.responses import ApiResponse, ok

router = APIRouter(prefix="/devices", tags=["devices"])


def _service(request: Request):
    return request.app.state.device_service


@router.get("", response_model=ApiResponse[list[Device]])
def list_devices(request: Request) -> ApiResponse[list[Device]]:
    return ok(_service(request).list_devices())


@router.post("", response_model=ApiResponse[Device], status_code=201)
def create_device(payload: DeviceCreate, request: Request) -> ApiResponse[Device]:
    return ok(_service(request).create_device(payload))


@router.get("/{device_id}", response_model=ApiResponse[Device])
def get_device(device_id: str, request: Request) -> ApiResponse[Device]:
    return ok(_service(request).get_device(device_id))


@router.put("/{device_id}", response_model=ApiResponse[Device])
def update_device(device_id: str, payload: DeviceUpdate, request: Request) -> ApiResponse[Device]:
    return ok(_service(request).update_device(device_id, payload))


@router.delete("/{device_id}", response_model=ApiResponse[dict])
def delete_device(device_id: str, request: Request) -> ApiResponse[dict]:
    return ok(_service(request).delete_device(device_id))


@router.post("/{device_id}/test", response_model=ApiResponse[ConnectivityTestResult])
def test_device(device_id: str, request: Request) -> ApiResponse[ConnectivityTestResult]:
    return ok(_service(request).test_connectivity(device_id))


@router.get("/{device_id}/targets", response_model=ApiResponse[list[dict]])
def get_device_targets(device_id: str, request: Request) -> ApiResponse[list[dict]]:
    return ok(_service(request).list_device_targets(device_id))