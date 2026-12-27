from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from backend.models.audit_run import (
    AuditRunManifest,
    AuditRunSummary,
    CreateRunRequest,
    PruneRunsReport,
    PruneRunsRequest,
    RunVerificationReport,
)
from backend.models.responses import ApiResponse, ok
from backend.services.audit_run_service import AuditRunService

router = APIRouter(prefix="/runs", tags=["audit-runs"])


def _get_service(request: Request) -> AuditRunService:
    return request.app.state.audit_run_service


@router.post("", response_model=ApiResponse[AuditRunManifest])
async def create_run(req: CreateRunRequest, request: Request) -> ApiResponse[AuditRunManifest]:
    svc = _get_service(request)
    return ok(await svc.start_run(req))


@router.post("/prune", response_model=ApiResponse[PruneRunsReport])
def prune_runs(req: PruneRunsRequest, request: Request) -> ApiResponse[PruneRunsReport]:
    return ok(_get_service(request).prune_runs(req))


@router.get("", response_model=ApiResponse[list[AuditRunSummary]])
def list_runs(request: Request) -> ApiResponse[list[AuditRunSummary]]:
    return ok(_get_service(request).list_runs())


@router.get("/{run_id}", response_model=ApiResponse[AuditRunManifest])
def get_run(run_id: str, request: Request) -> ApiResponse[AuditRunManifest]:
    return ok(_get_service(request).get_run(run_id))


@router.get("/{run_id}/verify", response_model=ApiResponse[RunVerificationReport])
def verify_run(run_id: str, request: Request) -> ApiResponse[RunVerificationReport]:
    return ok(_get_service(request).verify_run(run_id))


@router.get("/{run_id}/artifacts/{filename}")
def get_artifact(run_id: str, filename: str, request: Request) -> FileResponse:
    path = _get_service(request).get_artifact_path(run_id, filename)
    return FileResponse(path, media_type="image/png")