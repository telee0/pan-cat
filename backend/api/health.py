from __future__ import annotations

from fastapi import APIRouter, Request

from backend.models.responses import ApiResponse, ok

router = APIRouter(tags=["health"])


@router.get("/health", response_model=ApiResponse[dict])
def get_health(request: Request) -> ApiResponse[dict]:
    config_service = request.app.state.config_service
    return ok(config_service.get_health_summary())