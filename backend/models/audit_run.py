from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field

from backend.models.discovery import LocatorStrategy


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RunStatus(str, Enum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class TargetCaptureStatus(str, Enum):
    CAPTURED = "captured"
    FALLBACK_USED = "fallback_used"
    FAILED = "failed"


class ArtifactVerificationStatus(str, Enum):
    OK = "ok"
    MISSING = "missing"
    TAMPERED = "tampered"
    HASH_MISSING = "hash_missing"
    SKIPPED = "skipped"


class CreateRunRequest(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=64)
    group_id: str = Field(..., min_length=1, max_length=64)
    session_id: str | None = Field(default=None, max_length=64)
    continue_on_error: bool = True
    target_ids: list[str] | None = None
    capture_timeout_ms: int = Field(default=15_000, ge=1_000, le=120_000)


class RunTargetResult(BaseModel):
    target_id: str
    label: str
    route_url: str
    capture_mode: str
    status: TargetCaptureStatus
    used_strategy: LocatorStrategy | None = None
    used_locator_value: str | None = None
    artifact_filename: str | None = None
    sha256: str | None = None
    duration_ms: int = Field(default=0, ge=0)
    error: str | None = None


class AuditRunManifest(BaseModel):
    run_id: str
    device_id: str
    group_id: str
    family: str | None = None
    panos_minor: str | None = None
    status: RunStatus
    started_at: datetime
    completed_at: datetime
    session_id: str | None = None
    total_targets: int = 0
    captured_count: int = 0
    fallback_count: int = 0
    failed_count: int = 0
    results: list[RunTargetResult] = Field(default_factory=list)


class AuditRunSummary(BaseModel):
    run_id: str
    device_id: str
    group_id: str
    family: str | None = None
    panos_minor: str | None = None
    status: RunStatus
    started_at: datetime
    completed_at: datetime
    total_targets: int = 0
    captured_count: int = 0
    fallback_count: int = 0
    failed_count: int = 0


class ArtifactVerificationItem(BaseModel):
    target_id: str
    label: str
    artifact_filename: str | None = None
    status: ArtifactVerificationStatus
    expected_sha256: str | None = None
    actual_sha256: str | None = None
    detail: str


class RunVerificationCounts(BaseModel):
    ok: int = 0
    missing: int = 0
    tampered: int = 0
    hash_missing: int = 0
    skipped: int = 0


class RunVerificationReport(BaseModel):
    run_id: str
    verified: bool
    counts: RunVerificationCounts
    artifacts: list[ArtifactVerificationItem] = Field(default_factory=list)


class PruneRunsRequest(BaseModel):
    older_than_days: int | None = Field(default=None, ge=0)
    keep_last: int | None = Field(default=None, ge=0)
    run_ids: list[str] | None = None
    status: RunStatus | None = None
    dry_run: bool = True
    include_corrupt: bool = False


class PruneRunItem(BaseModel):
    run_id: str
    status: RunStatus
    started_at: datetime
    size_bytes: int
    deleted: bool
    reason: str


class PruneRunsReport(BaseModel):
    dry_run: bool
    matched_count: int
    deleted_count: int
    reclaimed_bytes: int
    runs: list[PruneRunItem] = Field(default_factory=list)
    corrupt_runs: list[str] = Field(default_factory=list)