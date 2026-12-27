from __future__ import annotations

from fastapi import APIRouter, Request

from backend.models.responses import ApiResponse, ok
from backend.models.session import (
    BrowserLaunchOptions,
    LoginTestResult,
    NavigationRequest,
    SessionInfo,
)

router = APIRouter(prefix="/browser", tags=["browser"])


def _service(request: Request):
    return request.app.state.browser_service


@router.get("/sessions", response_model=ApiResponse[list[SessionInfo]])
def list_sessions(request: Request) -> ApiResponse[list[SessionInfo]]:
    return ok(_service(request).list_sessions())


@router.post("/devices/{device_id}/login-test", response_model=ApiResponse[LoginTestResult])
async def test_device_login(
    device_id: str,
    options: BrowserLaunchOptions | None = None,
    request: Request = ...,
) -> ApiResponse[LoginTestResult]:
    result = await _service(request).test_login(device_id, options=options)
    return ok(result)


@router.post("/sessions/{session_id}/navigate", response_model=ApiResponse[SessionInfo])
async def navigate_session(
    session_id: str,
    payload: NavigationRequest,
    request: Request,
) -> ApiResponse[SessionInfo]:
    info = await _service(request).navigate_session(session_id, payload)
    return ok(info)


@router.delete("/sessions/{session_id}", response_model=ApiResponse[SessionInfo])
async def close_session(session_id: str, request: Request) -> ApiResponse[SessionInfo]:
    info = await _service(request).close_session(session_id)
    return ok(info)