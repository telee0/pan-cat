from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Locator, Page

from backend.engine.locator_engine import build_locator
from backend.models.audit_run import (
    AuditRunManifest,
    RunStatus,
    RunTargetResult,
    TargetCaptureStatus,
    utc_now,
)
from backend.models.discovery import (
    CandidateLocator,
    DiscoveryTarget,
    NavigationStep,
    TargetGroup,
    WaitCondition,
)

_SAFE_LABEL_RE = re.compile(r"[^a-zA-Z0-9_-]+")

_PAN_SPINNER_SELECTORS = (
    ".x-mask-loading",
    ".x-mask-msg",
    ".loading-indicator",
    "[aria-busy='true']",
)


def _slug_label(label: str) -> str:
    cleaned = _SAFE_LABEL_RE.sub("-", label.strip()).strip("-")
    return (cleaned or "target")[:60]


def _rebase_route_url(route_url: str, active_page_url: str) -> str:
    """Replace scheme/host/port in route_url with the active device's origin."""
    target = urlsplit(route_url)
    active = urlsplit(active_page_url)
    if not active.scheme or not active.netloc:
        return route_url
    return urlunsplit((active.scheme, active.netloc, target.path, target.query, target.fragment))


async def _looks_like_panos_login(page: Page) -> bool:
    url = (page.url or "").lower()
    if "login" in url or "php/login" in url:
        return True
    try:
        return await page.locator('input[type="password"]').count() > 0
    except Exception:
        return False


async def _apply_wait(page: Page, wait: WaitCondition) -> None:
    if wait.kind == "network_idle":
        await page.wait_for_load_state("networkidle", timeout=wait.timeout_ms)
    elif wait.kind == "selector_visible" and wait.selector:
        await page.locator(wait.selector).first.wait_for(state="visible", timeout=wait.timeout_ms)
    elif wait.kind == "selector_hidden" and wait.selector:
        await page.locator(wait.selector).first.wait_for(state="hidden", timeout=wait.timeout_ms)
    elif wait.kind == "timeout_ms":
        await page.wait_for_timeout(wait.timeout_ms)


async def _wait_for_pan_ui_settle(page: Page, timeout_ms: int = 15_000) -> None:
    """Wait for PAN-OS AJAX/ExtJS loading masks and spinners to finish without stalling."""
    deadline = time.monotonic() + min(timeout_ms, 8_000) / 1000.0

    # 1. Best-effort network idle (short cap)
    try:
        remaining = max(500, int((deadline - time.monotonic()) * 1000))
        await page.wait_for_load_state("networkidle", timeout=min(remaining, 4_000))
    except Exception:
        pass

    # 2. Only wait on spinners that are currently visible, sharing the remaining budget
    for ctx in [page, *page.frames]:
        if time.monotonic() >= deadline:
            break
        for selector in _PAN_SPINNER_SELECTORS:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                break
            try:
                loc = ctx.locator(selector).first
                if await loc.is_visible(timeout=200):
                    await loc.wait_for(state="hidden", timeout=min(remaining, 3_000))
            except Exception:
                pass

    # 3. Short final paint settle
    await page.wait_for_timeout(500)


async def _replay_navigation_steps(
    page: Page,
    steps: list[NavigationStep],
    timeout_ms: int = 15_000,
) -> None:
    """Replay recorded navigation steps (clicks / waits) across page and iframes."""
    for step_idx, step in enumerate(steps, start=1):
        contexts = [page, *page.frames]
        step_done = False
        last_err: Exception | None = None

        for attempt in range(2):
            for ctx in contexts:
                try:
                    loc = build_locator(ctx, step.locator.strategy, step.locator.value)
                    count = await loc.count()
                    for i in range(min(count, 10)):
                        item = loc.nth(i)
                        if await item.is_visible():
                            await item.scroll_into_view_if_needed(timeout=3_000)
                            if step.action == "wait_for":
                                await item.wait_for(
                                    state="visible",
                                    timeout=min(timeout_ms, 10_000),
                                )
                            else:
                                await item.click(timeout=min(timeout_ms, 10_000))
                                await _wait_for_pan_ui_settle(page, timeout_ms=timeout_ms)
                            step_done = True
                            break
                    if step_done:
                        break
                except Exception as exc:
                    last_err = exc

            if not step_done and step.description:
                desc_text = " ".join(step.description.split()).strip()
                if desc_text:
                    for ctx in contexts:
                        try:
                            candidates = [
                                ctx.get_by_role("tab", name=desc_text, exact=False),
                                ctx.get_by_text(desc_text, exact=False),
                            ]
                            for loc in candidates:
                                count = await loc.count()
                                for i in range(min(count, 10)):
                                    item = loc.nth(i)
                                    if await item.is_visible():
                                        await item.scroll_into_view_if_needed(timeout=3_000)
                                        if step.action == "wait_for":
                                            await item.wait_for(
                                                state="visible",
                                                timeout=min(timeout_ms, 10_000),
                                            )
                                        else:
                                            await item.click(timeout=min(timeout_ms, 10_000))
                                            await _wait_for_pan_ui_settle(page, timeout_ms=timeout_ms)
                                        step_done = True
                                        break
                                if step_done:
                                    break
                            if step_done:
                                break
                        except Exception as exc:
                            last_err = exc
            if step_done:
                break
            if attempt == 0:
                await page.wait_for_timeout(min(timeout_ms, 2_000))

        if not step_done:
            desc = step.description or f"{step.locator.strategy.value}:{step.locator.value}"
            frames_info = f"frames={len(contexts)}"
            detail = f" ({frames_info}; {last_err})" if last_err else f" ({frames_info})"
            raise RuntimeError(f"Navigation step {step_idx} failed: {desc}{detail}")


async def _resolve_locator(
    page: Page,
    target: DiscoveryTarget,
    timeout_ms: int = 10_000,
) -> tuple[CandidateLocator, Locator, bool]:
    ordered: list[tuple[CandidateLocator, bool]] = []
    if target.primary_locator is not None:
        ordered.append((target.primary_locator, False))
    for fb in target.fallback_locators:
        ordered.append((fb, True))

    if not ordered:
        raise RuntimeError("No locator configured for element capture.")

    errors: list[str] = []
    contexts = [page, *page.frames]

    for candidate, is_fallback in ordered:
        label = "fallback" if is_fallback else "primary"
        for attempt in range(2):
            for ctx in contexts:
                try:
                    loc = build_locator(ctx, candidate.strategy, candidate.value)
                    count = await loc.count()
                    for i in range(min(count, 10)):
                        item = loc.nth(i)
                        if await item.is_visible():
                            await item.scroll_into_view_if_needed(timeout=3_000)
                            return candidate, item, is_fallback
                except Exception as exc:
                    if attempt == 1:
                        errors.append(f"[{label}] {candidate.strategy.value}:{candidate.value} -> {exc}")
            if attempt == 0:
                await page.wait_for_timeout(min(timeout_ms, 2_000))

    raise RuntimeError(" | ".join(errors) or "No visible matching locator found.")


async def execute_target_group_run(
    page: Page,
    *,
    run_id: str,
    device_id: str,
    group: TargetGroup,
    run_dir: Path,
    session_id: str | None = None,
    continue_on_error: bool = True,
    target_ids: set[str] | None = None,
    capture_timeout_ms: int = 15_000,
    started_at: datetime | None = None,
) -> AuditRunManifest:
    run_dir.mkdir(parents=True, exist_ok=True)
    run_started = started_at or utc_now()

    selected_targets = [
        t for t in group.targets if target_ids is None or t.target_id in target_ids
    ]

    results: list[RunTargetResult] = []
    current_route: str | None = None
    active_origin_url = page.url

    for idx, target in enumerate(selected_targets, start=1):
        t0 = time.monotonic()
        filename = f"{idx:02d}_{_slug_label(target.label)}_{target.target_id}.png"
        out_path = run_dir / filename
        resolved_route = (
            _rebase_route_url(target.route_url, active_origin_url)
            if target.route_url
            else None
        )

        try:
            if resolved_route and resolved_route != current_route:
                await page.goto(
                    resolved_route,
                    wait_until="domcontentloaded",
                    timeout=capture_timeout_ms,
                )
                current_route = resolved_route

            if await _looks_like_panos_login(page):
                raise RuntimeError("AUTH_REQUIRED: Device session is not logged in.")

            await _apply_wait(page, target.wait)
            await _wait_for_pan_ui_settle(page, timeout_ms=capture_timeout_ms)

            if target.navigation_steps:
                await _replay_navigation_steps(
                    page,
                    target.navigation_steps,
                    timeout_ms=capture_timeout_ms,
                )
                await _wait_for_pan_ui_settle(page, timeout_ms=min(capture_timeout_ms, 5_000))

            used_locator: CandidateLocator | None = None
            status = TargetCaptureStatus.CAPTURED

            if target.capture_mode == "element":
                used_locator, matched_loc, is_fallback = await _resolve_locator(
                    page,
                    target,
                    timeout_ms=capture_timeout_ms,
                )
                try:
                    await matched_loc.scroll_into_view_if_needed(timeout=min(capture_timeout_ms, 5_000))
                except Exception:
                    pass
                try:
                    if used_locator and used_locator.value.strip() == "html > body > div:nth-of-type(2)":
                        await page.wait_for_timeout(2500)
                    await matched_loc.screenshot(path=str(out_path), timeout=capture_timeout_ms)
                except Exception:
                    await _wait_for_pan_ui_settle(page, timeout_ms=min(capture_timeout_ms, 5_000))
                    used_locator, matched_loc, is_fallback = await _resolve_locator(
                        page,
                        target,
                        timeout_ms=capture_timeout_ms,
                    )
                    await matched_loc.screenshot(path=str(out_path), timeout=capture_timeout_ms)
                status = TargetCaptureStatus.FALLBACK_USED if is_fallback else TargetCaptureStatus.CAPTURED
            elif target.capture_mode == "full_page":
                await page.screenshot(path=str(out_path), full_page=True, timeout=capture_timeout_ms)
            else:
                await page.screenshot(path=str(out_path), full_page=False, timeout=capture_timeout_ms)

            digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
            results.append(
                RunTargetResult(
                    target_id=target.target_id,
                    label=target.label,
                    route_url=resolved_route or target.route_url,
                    capture_mode=target.capture_mode,
                    status=status,
                    used_strategy=used_locator.strategy if used_locator else None,
                    used_locator_value=used_locator.value if used_locator else None,
                    artifact_filename=filename,
                    sha256=digest,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            )
        except Exception as exc:
            err_msg = str(exc)
            results.append(
                RunTargetResult(
                    target_id=target.target_id,
                    label=target.label,
                    route_url=resolved_route or target.route_url,
                    capture_mode=target.capture_mode,
                    status=TargetCaptureStatus.FAILED,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    error=err_msg,
                )
            )
            if "AUTH_REQUIRED" in err_msg or not continue_on_error:
                break

    captured_count = sum(1 for r in results if r.status == TargetCaptureStatus.CAPTURED)
    fallback_count = sum(1 for r in results if r.status == TargetCaptureStatus.FALLBACK_USED)
    failed_count = sum(1 for r in results if r.status == TargetCaptureStatus.FAILED)

    if failed_count == 0 and len(results) == len(selected_targets):
        overall = RunStatus.COMPLETED
    elif (captured_count + fallback_count) > 0:
        overall = RunStatus.PARTIAL
    else:
        overall = RunStatus.FAILED

    manifest = AuditRunManifest(
        run_id=run_id,
        device_id=device_id,
        group_id=group.group_id,
        family=group.family,
        panos_minor=group.panos_minor,
        status=overall,
        started_at=run_started,
        completed_at=utc_now(),
        session_id=session_id,
        continue_on_error=continue_on_error,
        total_targets=len(selected_targets),
        captured_count=captured_count,
        fallback_count=fallback_count,
        failed_count=failed_count,
        results=results,
    )
    (run_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest