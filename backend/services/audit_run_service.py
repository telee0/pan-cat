from __future__ import annotations

import hashlib
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.engine.audit_runner import execute_target_group_run
from backend.models.audit_run import (
    ArtifactVerificationItem,
    ArtifactVerificationStatus,
    AuditRunManifest,
    AuditRunSummary,
    CreateRunRequest,
    PruneRunItem,
    PruneRunsReport,
    PruneRunsRequest,
    RunStatus,
    RunVerificationCounts,
    RunVerificationReport,
)
from backend.models.discovery import DiscoveryTarget
from backend.models.responses import NotFoundError, ValidationError
from backend.models.session import BrowserLaunchOptions
from backend.services.browser_service import BrowserService
from backend.services.device_service import DeviceService
from backend.services.discovery_service import DiscoveryService
from backend.utils.identifiers import validate_identifier


class AuditRunService:
    def __init__(
        self,
        root_dir: Path,
        browser_service: BrowserService,
        discovery_service: DiscoveryService,
        device_service: DeviceService,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.browser_service = browser_service
        self.discovery_service = discovery_service
        self.device_service = device_service
        self.runs_dir = self.root_dir / "artifacts" / "runs"
        self.staging_dir = self.root_dir / "artifacts" / ".staging"

    def _run_dir(self, run_id: str) -> Path:
        clean_id = validate_identifier(run_id)
        runs_root = self.runs_dir.resolve()
        run_dir = (runs_root / clean_id).resolve()
        if run_dir.parent != runs_root:
            raise ValidationError("Invalid audit run path.")
        return run_dir

    def _staging_run_dir(self, run_id: str) -> Path:
        clean_id = validate_identifier(run_id)
        staging_root = self.staging_dir.resolve()
        staging_dir = (staging_root / clean_id).resolve()
        if staging_dir.parent != staging_root:
            raise ValidationError("Invalid staging run path.")
        return staging_dir

    def list_runs(self) -> list[AuditRunSummary]:
        if not self.runs_dir.exists():
            return []
        summaries: list[AuditRunSummary] = []
        for entry in sorted(self.runs_dir.iterdir(), reverse=True):
            manifest_path = entry / "manifest.json"
            if not entry.is_dir() or not manifest_path.exists():
                continue
            try:
                manifest = AuditRunManifest.model_validate_json(
                    manifest_path.read_text(encoding="utf-8")
                )
            except Exception:
                continue
            summaries.append(
                AuditRunSummary(
                    run_id=manifest.run_id,
                    device_id=manifest.device_id,
                    group_id=manifest.group_id,
                    family=manifest.family,
                    panos_minor=manifest.panos_minor,
                    status=manifest.status,
                    started_at=manifest.started_at,
                    completed_at=manifest.completed_at,
                    total_targets=manifest.total_targets,
                    captured_count=manifest.captured_count,
                    fallback_count=manifest.fallback_count,
                    failed_count=manifest.failed_count,
                )
            )
        return summaries

    def get_run(self, run_id: str) -> AuditRunManifest:
        run_dir = self._run_dir(run_id)
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.exists():
            raise NotFoundError(f"Audit run '{run_id}' not found.")
        return AuditRunManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )

    def get_artifact_path(self, run_id: str, filename: str) -> Path:
        run_dir = self._run_dir(run_id)
        safe_name = Path(filename).name
        if safe_name != filename:
            raise ValidationError("Invalid artifact filename.")
        artifact_path = (run_dir / safe_name).resolve()
        if artifact_path.parent != run_dir or not artifact_path.exists():
            raise NotFoundError(f"Artifact '{filename}' not found for run '{run_id}'.")
        return artifact_path

    def verify_run(self, run_id: str) -> RunVerificationReport:
        manifest = self.get_run(run_id)
        run_dir = self._run_dir(manifest.run_id)

        checks: list[ArtifactVerificationItem] = []
        counts = RunVerificationCounts()

        for item in manifest.results:
            if not item.artifact_filename:
                counts.skipped += 1
                checks.append(
                    ArtifactVerificationItem(
                        target_id=item.target_id,
                        label=item.label,
                        artifact_filename=None,
                        status=ArtifactVerificationStatus.SKIPPED,
                        expected_sha256=item.sha256,
                        actual_sha256=None,
                        detail=item.error or "No artifact produced",
                    )
                )
                continue

            safe_name = Path(item.artifact_filename).name
            artifact_path = (run_dir / safe_name).resolve()
            if artifact_path.parent != run_dir or safe_name != item.artifact_filename:
                counts.tampered += 1
                checks.append(
                    ArtifactVerificationItem(
                        target_id=item.target_id,
                        label=item.label,
                        artifact_filename=item.artifact_filename,
                        status=ArtifactVerificationStatus.TAMPERED,
                        expected_sha256=item.sha256,
                        actual_sha256=None,
                        detail="Unsafe artifact path in manifest",
                    )
                )
                continue

            if not artifact_path.exists():
                counts.missing += 1
                checks.append(
                    ArtifactVerificationItem(
                        target_id=item.target_id,
                        label=item.label,
                        artifact_filename=item.artifact_filename,
                        status=ArtifactVerificationStatus.MISSING,
                        expected_sha256=item.sha256,
                        actual_sha256=None,
                        detail="PNG file missing on disk",
                    )
                )
                continue

            actual_sha = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
            if not item.sha256:
                counts.hash_missing += 1
                checks.append(
                    ArtifactVerificationItem(
                        target_id=item.target_id,
                        label=item.label,
                        artifact_filename=item.artifact_filename,
                        status=ArtifactVerificationStatus.HASH_MISSING,
                        expected_sha256=None,
                        actual_sha256=actual_sha,
                        detail="Manifest missing recorded SHA-256",
                    )
                )
                continue

            if actual_sha.lower() != item.sha256.lower():
                counts.tampered += 1
                checks.append(
                    ArtifactVerificationItem(
                        target_id=item.target_id,
                        label=item.label,
                        artifact_filename=item.artifact_filename,
                        status=ArtifactVerificationStatus.TAMPERED,
                        expected_sha256=item.sha256,
                        actual_sha256=actual_sha,
                        detail="SHA-256 mismatch",
                    )
                )
                continue

            counts.ok += 1
            checks.append(
                ArtifactVerificationItem(
                    target_id=item.target_id,
                    label=item.label,
                    artifact_filename=item.artifact_filename,
                    status=ArtifactVerificationStatus.OK,
                    expected_sha256=item.sha256,
                    actual_sha256=actual_sha,
                    detail="Verified",
                )
            )

        failures = counts.missing + counts.tampered + counts.hash_missing
        return RunVerificationReport(
            run_id=manifest.run_id,
            verified=failures == 0,
            counts=counts,
            artifacts=checks,
        )

    @staticmethod
    def _dir_size_bytes(directory: Path) -> int:
        total = 0
        for child in directory.rglob("*"):
            if child.is_file():
                total += child.stat().st_size
        return total

    def _find_corrupt_run_dirs(self, runs_dir: Path) -> list[tuple[str, Path, datetime]]:
        if not runs_dir.exists():
            return []
        corrupt: list[tuple[str, Path, datetime]] = []
        for entry in sorted(runs_dir.iterdir(), reverse=True):
            if not entry.is_dir():
                continue
            manifest_path = entry / "manifest.json"
            is_valid_manifest = False
            if manifest_path.exists():
                try:
                    AuditRunManifest.model_validate_json(
                        manifest_path.read_text(encoding="utf-8")
                    )
                    is_valid_manifest = True
                except Exception:
                    is_valid_manifest = False
            if is_valid_manifest:
                continue

            try:
                clean_id = validate_identifier(entry.name)
            except ValidationError:
                continue

            resolved = (runs_dir / clean_id).resolve()
            if resolved.parent != runs_dir or not resolved.exists():
                continue

            mtime = datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc)
            corrupt.append((clean_id, resolved, mtime))
        return corrupt

    def cleanup_broken_and_orphan_runs(self) -> dict[str, list[str]]:
        removed_staging: list[str] = []
        removed_corrupt: list[str] = []
        removed_incomplete: list[str] = []

        # 1. Clear any crashed staging directories
        if self.staging_dir.exists():
            staging_root = self.staging_dir.resolve()
            for entry in sorted(staging_root.iterdir()):
                if entry.is_dir() and entry.resolve().parent == staging_root:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed_staging.append(entry.name)

        # 2. Clear empty, missing-manifest, or invalid-manifest directories
        runs_dir = self.runs_dir.resolve()
        for clean_id, run_dir, _ in self._find_corrupt_run_dirs(runs_dir):
            if run_dir.parent == runs_dir and run_dir.exists():
                shutil.rmtree(run_dir, ignore_errors=True)
                removed_corrupt.append(clean_id)

        # 3. Clear runs whose manifest references missing artifact PNGs
        if runs_dir.exists():
            for entry in sorted(runs_dir.iterdir()):
                if not entry.is_dir():
                    continue
                manifest_path = entry / "manifest.json"
                if not manifest_path.exists():
                    continue
                try:
                    manifest = AuditRunManifest.model_validate_json(
                        manifest_path.read_text(encoding="utf-8")
                    )
                except Exception:
                    continue

                has_missing = any(
                    item.artifact_filename
                    and not (entry / Path(item.artifact_filename).name).exists()
                    for item in manifest.results
                )
                if has_missing and entry.resolve().parent == runs_dir:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed_incomplete.append(entry.name)

        return {
            "staging": removed_staging,
            "corrupt": removed_corrupt,
            "incomplete": removed_incomplete,
        }

    def prune_runs(self, req: PruneRunsRequest) -> PruneRunsReport:
        if req.older_than_days is None and req.keep_last is None and not req.run_ids:
            raise ValidationError(
                "Specify at least one retention filter: older_than_days, keep_last, or run_ids."
            )

        selected_ids = (
            {validate_identifier(rid) for rid in req.run_ids}
            if req.run_ids
            else None
        )

        runs_dir = self.runs_dir.resolve()
        summaries = self.list_runs()
        if req.status is not None:
            summaries = [r for r in summaries if r.status == req.status]

        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=req.older_than_days)
            if req.older_than_days is not None
            else None
        )

        candidates: list[tuple[PruneRunItem, Path]] = []
        for index, summary in enumerate(summaries):
            reasons: list[str] = []
            if selected_ids is not None and summary.run_id in selected_ids:
                reasons.append("explicitly selected")
            if req.keep_last is not None and index >= req.keep_last:
                reasons.append(f"beyond keep-last={req.keep_last}")
            if cutoff is not None and summary.started_at < cutoff:
                reasons.append(f"older than {req.older_than_days}d")

            if selected_ids is not None:
                matches = summary.run_id in selected_ids
            elif req.keep_last is not None and cutoff is not None:
                matches = index >= req.keep_last and summary.started_at < cutoff
            else:
                matches = bool(reasons)

            if not matches:
                continue

            clean_id = validate_identifier(summary.run_id)
            run_dir = (runs_dir / clean_id).resolve()
            if run_dir.parent != runs_dir or not run_dir.exists():
                continue

            item = PruneRunItem(
                run_id=clean_id,
                status=summary.status,
                started_at=summary.started_at,
                size_bytes=self._dir_size_bytes(run_dir),
                deleted=False,
                reason=", ".join(reasons),
            )
            candidates.append((item, run_dir))

        corrupt_entries = self._find_corrupt_run_dirs(runs_dir)
        corrupt_names = [name for name, _, _ in corrupt_entries]

        if req.include_corrupt and req.status is None and selected_ids is None:
            for clean_id, run_dir, mtime in corrupt_entries:
                if cutoff is not None and mtime >= cutoff:
                    continue
                reason = (
                    f"corrupt/missing manifest, older than {req.older_than_days}d"
                    if cutoff is not None
                    else "corrupt/missing manifest"
                )
                item = PruneRunItem(
                    run_id=clean_id,
                    status=RunStatus.FAILED,
                    started_at=mtime,
                    size_bytes=self._dir_size_bytes(run_dir),
                    deleted=False,
                    reason=reason,
                )
                candidates.append((item, run_dir))

        if not req.dry_run:
            for item, run_dir in candidates:
                if run_dir.parent == runs_dir and run_dir.exists():
                    shutil.rmtree(run_dir)
                    item.deleted = True

        items = [item for item, _ in candidates]
        deleted_count = sum(1 for item in items if item.deleted)
        reclaimed_bytes = sum(
            item.size_bytes for item in items if (item.deleted or req.dry_run)
        )

        return PruneRunsReport(
            dry_run=req.dry_run,
            matched_count=len(items),
            deleted_count=deleted_count,
            reclaimed_bytes=reclaimed_bytes,
            runs=items,
            corrupt_runs=corrupt_names,
        )

    async def start_run(self, req: CreateRunRequest) -> AuditRunManifest:
        started_at = datetime.now(timezone.utc)
        device = self.device_service.get_device(req.device_id)
        group = self.discovery_service.get_group(req.group_id)

        targets: list[DiscoveryTarget] = list(group.targets)
        wanted: set[str] | None = None
        if req.target_ids:
            wanted = set(req.target_ids)
            targets = [t for t in targets if t.target_id in wanted]
            if not targets:
                raise ValidationError("No matching targets found in target group.")

        run_id = f"run_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
        final_run_dir = self._run_dir(run_id)
        staging_run_dir = self._staging_run_dir(run_id)

        session_id = req.session_id
        auto_created_session = False

        if not session_id:
            sessions = self.browser_service.list_sessions()
            matching = next(
                (
                    s
                    for s in sessions
                    if getattr(s, "device_id", None) == device.device_id
                    and getattr(getattr(s, "state", None), "value", getattr(s, "state", None))
                    not in {"closed", "failed", "expired"}
                ),
                None,
            )
            if matching is not None:
                session_id = matching.session_id
            else:
                ignore_ssl = getattr(device, "ignore_https_errors", None)
                if ignore_ssl is None:
                    verify_ssl = getattr(device, "verify_ssl", None)
                    ignore_ssl = False if verify_ssl is True else True

                launch_options = BrowserLaunchOptions(
                    ignore_https_errors=bool(ignore_ssl),
                    keep_open=True,
                )
                login_result = await self.browser_service.test_login(
                    device.device_id,
                    options=launch_options,
                )
                session_id = getattr(login_result, "session_id", None)
                if not getattr(login_result, "authenticated", False):
                    detail = getattr(login_result, "message", None) or "Authentication failed."
                    raise ValidationError(
                        f"Auto-session login failed for device '{device.device_id}': {detail}"
                    )
                if not session_id:
                    raise ValidationError(
                        f"Auto-session login for device '{device.device_id}' did not return a session_id."
                    )
                auto_created_session = True

        run_succeeded = False
        try:
            page = await self.browser_service.get_session_page(session_id)
            staging_run_dir.mkdir(parents=True, exist_ok=True)

            raw_base = getattr(device, "base_url", None)
            if raw_base:
                base_url = str(raw_base).rstrip("/")
            elif getattr(device, "management_address", None):
                addr = str(device.management_address).strip().rstrip("/")
                port = getattr(device, "management_port", None)
                if addr.startswith(("http://", "https://")):
                    base_url = addr
                else:
                    base_url = f"https://{addr}:{port}" if port else f"https://{addr}"
            else:
                base_url = ""

            resolved_targets: list[DiscoveryTarget] = []
            for target in targets:
                if hasattr(self.browser_service, "build_route_url"):
                    full_url = self.browser_service.build_route_url(device, target.route_url)
                elif target.route_url.startswith(("http://", "https://")):
                    full_url = target.route_url
                else:
                    suffix = (
                        target.route_url
                        if target.route_url.startswith("/")
                        else f"/{target.route_url}"
                    )
                    full_url = f"{base_url}{suffix}" if base_url else target.route_url
                resolved_targets.append(target.model_copy(update={"route_url": full_url}))

            resolved_group = group.model_copy(
                update={
                    "targets": resolved_targets,
                    "family": group.family or getattr(device, "family", None),
                    "panos_minor": group.panos_minor or getattr(device, "panos_minor", None),
                }
            )

            manifest = await execute_target_group_run(
                page,
                run_id=run_id,
                device_id=device.device_id,
                group=resolved_group,
                run_dir=staging_run_dir,
                session_id=session_id,
                continue_on_error=req.continue_on_error,
                target_ids=wanted,
                capture_timeout_ms=req.capture_timeout_ms,
                started_at=started_at,
            )

            if not (staging_run_dir / "manifest.json").exists():
                raise ValidationError("Run completed without writing manifest.json.")

            final_run_dir.parent.mkdir(parents=True, exist_ok=True)
            staging_run_dir.rename(final_run_dir)
            run_succeeded = True
            return manifest
        finally:
            if not run_succeeded and staging_run_dir.exists():
                shutil.rmtree(staging_run_dir, ignore_errors=True)
            if auto_created_session and session_id:
                try:
                    await self.browser_service.close_session(session_id)
                except Exception:
                    pass