from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from backend.models.responses import ApiResponse, AppError, ok

router = APIRouter(prefix="/credentials", tags=["credentials"])


class CredentialCreateRequest(BaseModel):
    ref_id: str = Field(..., min_length=1, description="Basename for config/credentials/<ref_id>.enc")
    username: str = Field(..., min_length=1)
    secret: str = Field(..., min_length=1)


def _normalize_ref(ref_id: str) -> str:
    return ref_id.strip().lower()


@router.get("", response_model=ApiResponse[list[str]])
def list_credentials(request: Request) -> ApiResponse[list[str]]:
    device_service = request.app.state.device_service
    refs = device_service.credential_manager.list_file_credentials()
    return ok(sorted(refs))


@router.get("/details", response_model=ApiResponse[list[dict[str, Any]]])
def list_credential_details(request: Request) -> ApiResponse[list[dict[str, Any]]]:
    device_service = request.app.state.device_service
    items = device_service.credential_manager.list_file_credential_metadata()
    return ok(items)


@router.post("", response_model=ApiResponse[dict[str, str]])
def save_credential(
    payload: CredentialCreateRequest,
    request: Request,
) -> ApiResponse[dict[str, str]]:
    ref_id = _normalize_ref(payload.ref_id)
    if not ref_id:
        raise AppError(
            code="INVALID_CREDENTIAL_REF",
            message="Credential ref_id cannot be empty.",
            status_code=400,
        )
    device_service = request.app.state.device_service
    saved_id = device_service.credential_manager.set_file_credential(
        ref_id=ref_id,
        username=payload.username.strip(),
        secret=payload.secret,
    )
    return ok({"ref_id": saved_id})


@router.delete("/{ref_id}", response_model=ApiResponse[dict[str, str]])
def delete_credential(ref_id: str, request: Request) -> ApiResponse[dict[str, str]]:
    normalized = _normalize_ref(ref_id)
    device_service = request.app.state.device_service
    dependents = [
        d.device_id
        for d in device_service.list_devices()
        if (d.credential_ref or "").strip().lower() == normalized
    ]
    if dependents:
        raise AppError(
            code="CREDENTIAL_IN_USE",
            message=f"Cannot delete '{normalized}' because it is used by: {', '.join(dependents)}",
            status_code=409,
            context={"credential_ref": normalized, "devices": dependents},
        )
    deleted_id = device_service.credential_manager.delete_file_credential(normalized)
    return ok({"ref_id": deleted_id})