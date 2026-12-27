from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request

from backend.models.responses import ApiResponse, ok

router = APIRouter(prefix="/profiles", tags=["profiles"])


def _profiles_dir(request: Request) -> Path:
    return request.app.state.config_service.root_dir / "config" / "profiles"


@router.get("", response_model=ApiResponse[list[str]])
def list_profiles(request: Request) -> ApiResponse[list[str]]:
    profiles_dir = _profiles_dir(request)
    if not profiles_dir.is_dir():
        return ok([])
    names = sorted(
        p.stem
        for p in profiles_dir.glob("*.json")
        if p.is_file() and not p.name.startswith(".")
    )
    return ok(names)