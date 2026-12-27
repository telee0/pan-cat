from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from backend.models.discovery import (
    ExtractRequest,
    ExtractResponse,
    RecordStepsRequest,
    RecordStepsResponse,
    SaveTargetsRequest,
    TargetGroup,
    ValidateLocatorRequest,
    ValidateLocatorResponse,
)
from backend.models.responses import ApiResponse, NotFoundError, ok
from backend.services.discovery_service import DiscoveryService
from backend.utils.identifiers import validate_identifier

router = APIRouter(prefix="/discovery", tags=["discovery"])


def _get_service(request: Request) -> DiscoveryService:
    svc = getattr(request.app.state, "discovery_service", None)
    if svc is None:
        root_dir = getattr(request.app.state, "root_dir", Path("."))
        svc = DiscoveryService(root_dir=root_dir, browser_service=request.app.state.browser_service)
        request.app.state.discovery_service = svc
    return svc


@router.post("/extract", response_model=ApiResponse[ExtractResponse])
async def extract_elements(req: ExtractRequest, request: Request) -> ApiResponse[ExtractResponse]:
    svc = _get_service(request)
    return ok(await svc.extract_elements(req))


@router.post("/validate", response_model=ApiResponse[ValidateLocatorResponse])
async def validate_locator_endpoint(
    req: ValidateLocatorRequest, request: Request
) -> ApiResponse[ValidateLocatorResponse]:
    svc = _get_service(request)
    return ok(await svc.validate(req))


@router.post("/record-steps", response_model=ApiResponse[RecordStepsResponse])
async def record_steps_endpoint(
    req: RecordStepsRequest, request: Request
) -> ApiResponse[RecordStepsResponse]:
    svc = _get_service(request)
    return ok(await svc.record_steps(req))


@router.get("/groups", response_model=ApiResponse[list[TargetGroup]])
def list_groups(request: Request) -> ApiResponse[list[TargetGroup]]:
    return ok(_get_service(request).list_groups())


@router.get("/groups/{group_id}", response_model=ApiResponse[TargetGroup])
def get_group(group_id: str, request: Request) -> ApiResponse[TargetGroup]:
    return ok(_get_service(request).get_group(group_id))


class RenameGroupRequest(BaseModel):
    new_group_id: str | None = None
    name: str | None = None


@router.patch("/groups/{group_id}", response_model=ApiResponse[TargetGroup])
def rename_group(
    group_id: str, req: RenameGroupRequest, request: Request
) -> ApiResponse[TargetGroup]:
    return ok(
        _get_service(request).rename_group(
            group_id=group_id,
            new_group_id=req.new_group_id,
            name=req.name,
        )
    )


@router.delete("/groups/{group_id}", response_model=ApiResponse[dict[str, str]])
def delete_group(group_id: str, request: Request) -> ApiResponse[dict[str, str]]:
    return ok(_get_service(request).delete_group(group_id))


@router.delete("/groups/{group_id}/targets/{target_id}", response_model=ApiResponse[TargetGroup])
def delete_group_target(
    group_id: str, target_id: str, request: Request
) -> ApiResponse[TargetGroup]:
    return ok(_get_service(request).delete_target(group_id, target_id))


@router.post("/groups/targets", response_model=ApiResponse[TargetGroup])
def save_group_targets(req: SaveTargetsRequest, request: Request) -> ApiResponse[TargetGroup]:
    return ok(_get_service(request).save_targets(req))


@router.get("/thumbnails/{filename}")
def get_thumbnail(filename: str, request: Request) -> FileResponse:
    safe_name = Path(filename).name
    validate_identifier(Path(safe_name).stem)
    svc = _get_service(request)
    path = svc.thumbnails_dir / safe_name
    if not path.exists() or path.suffix.lower() != ".png":
        raise NotFoundError("Thumbnail not found.")
    return FileResponse(path, media_type="image/png")