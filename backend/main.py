from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api.audit_runs import router as audit_runs_router
from backend.api.browser import router as browser_router
from backend.api.credentials import router as credentials_router
from backend.api.devices import router as devices_router
from backend.api.discovery import router as discovery_router
from backend.api.health import router as health_router
from backend.api.profiles import router as profiles_router
from backend.models.responses import AppError, fail
from backend.services.audit_run_service import AuditRunService
from backend.services.browser_service import BrowserService
from backend.services.config_service import ConfigService
from backend.services.device_service import DeviceService
from backend.services.discovery_service import DiscoveryService
from backend.utils.logging import configure_logging, get_logger

REPO_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = REPO_ROOT / "frontend"


def create_app(root_dir: Path | None = None) -> FastAPI:
    effective_root = (root_dir or REPO_ROOT).resolve()
    config_service = ConfigService(root_dir=effective_root)
    device_service = DeviceService(root_dir=effective_root)
    browser_service = BrowserService(
        root_dir=effective_root,
        device_service=device_service,
        config_service=config_service,
    )
    discovery_service = DiscoveryService(
        root_dir=effective_root,
        browser_service=browser_service,
    )
    audit_run_service = AuditRunService(
        root_dir=effective_root,
        browser_service=browser_service,
        discovery_service=discovery_service,
        device_service=device_service,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = config_service.load_application_config()
        configure_logging(cfg.logging, root_dir=effective_root)
        logger = get_logger("application", event="startup")
        logger.info("PAN CAT starting", extra={"context": {"root_dir": str(effective_root)}})
        app.state.config_service = config_service
        app.state.device_service = device_service
        app.state.browser_service = browser_service
        app.state.discovery_service = discovery_service
        app.state.audit_run_service = audit_run_service

        cleanup_report = audit_run_service.cleanup_broken_and_orphan_runs()
        if any(cleanup_report.values()):
            logger.info(
                "Startup run cleanup completed",
                extra={"context": cleanup_report},
            )

        try:
            yield
        finally:
            await browser_service.shutdown()
            logger.info("PAN CAT shutting down")

    app = FastAPI(
        title="PAN CAT API",
        version="0.4.0",
        lifespan=lifespan,
    )
    app.state.config_service = config_service
    app.state.device_service = device_service
    app.state.browser_service = browser_service
    app.state.discovery_service = discovery_service
    app.state.audit_run_service = audit_run_service
    app.include_router(health_router, prefix="/api")
    app.include_router(devices_router, prefix="/api")
    app.include_router(credentials_router, prefix="/api")
    app.include_router(profiles_router, prefix="/api")
    app.include_router(browser_router, prefix="/api")
    app.include_router(discovery_router, prefix="/api")
    app.include_router(audit_runs_router, prefix="/api")

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        payload = fail(
            exc.code,
            exc.message,
            context=exc.context,
            retryable=exc.retryable,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        logger = get_logger("api", event="unhandled_error")
        logger.exception("Unhandled server error")
        payload = fail("INTERNAL_ERROR", "An unexpected error occurred.", retryable=True)
        return JSONResponse(status_code=500, content=payload.model_dump())

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    if FRONTEND_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="assets")

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

        @app.get("/discovery", include_in_schema=False)
        def serve_discovery() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "discovery.html")

        @app.get("/runs", include_in_schema=False)
        def serve_runs() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "runs.html")

    return app


app = create_app()

@app.middleware("http")
async def disable_static_cache(request, call_next):
    response = await call_next(request)
    path = request.url.path.lower()
    content_type = response.headers.get("content-type", "").lower()
    if path == "/" or path.endswith((".html", ".js", ".css")) or any(t in content_type for t in ("text/html", "javascript", "text/css")):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
    )