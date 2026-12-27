from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from playwright.async_api import Page

from backend.engine.locator_engine import generate_candidate_locators, validate_locator
from backend.models.discovery import BoundingBox, ExtractedElement

logger = logging.getLogger(__name__)

_SNAPSHOT_ENV_VAR = "PAN_CAT_SAVE_PAGE_SNAPSHOTS"
_THUMBNAIL_TTL_ENV_VAR = "PAN_CAT_THUMBNAIL_TTL_SECONDS"
_DEFAULT_THUMBNAIL_TTL_SECONDS = 86400.0
_THUMBNAIL_FILE_RE = re.compile(r"^el_[0-9a-f]{12}\.png$")

_DYNAMIC_ID_RE = re.compile(
    r"(?:ext-gen|ext-comp|x-auto-\d+|ember|react-)",
    re.IGNORECASE,
)


def _is_stable_id(el_id: str | None) -> bool:
    if not el_id:
        return False
    return _DYNAMIC_ID_RE.search(el_id.strip()) is None


def _snapshots_enabled() -> bool:
    """Return True when PAN_CAT_SAVE_PAGE_SNAPSHOTS enables HTML/MHTML dumps."""
    val = os.getenv(_SNAPSHOT_ENV_VAR, "").strip().lower()
    return val in {"1", "true", "yes", "on"}


def _thumbnail_ttl_seconds() -> float | None:
    """Return TTL in seconds for stale thumbnail pruning, or None to disable."""
    raw = os.getenv(_THUMBNAIL_TTL_ENV_VAR, "").strip()
    if not raw:
        return _DEFAULT_THUMBNAIL_TTL_SECONDS
    try:
        ttl = float(raw)
    except ValueError:
        logger.warning(
            "[discovery] Invalid %s=%r; using default TTL",
            _THUMBNAIL_TTL_ENV_VAR,
            raw,
        )
        return _DEFAULT_THUMBNAIL_TTL_SECONDS
    return None if ttl <= 0 else ttl


def _prune_stale_thumbnails(thumbnails_dir: Path, ttl_seconds: float | None) -> int:
    """Remove old generated thumbnails without touching active/recent sessions."""
    if ttl_seconds is None or not thumbnails_dir.exists():
        return 0
    cutoff = time.time() - ttl_seconds
    removed = 0
    try:
        entries = list(thumbnails_dir.iterdir())
    except OSError as exc:
        logger.debug("[discovery] Thumbnail prune scan skipped for %s: %s", thumbnails_dir, exc)
        return 0

    for entry in entries:
        if not entry.is_file() or not _THUMBNAIL_FILE_RE.match(entry.name):
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
                removed += 1
        except OSError as exc:
            logger.debug("[discovery] Thumbnail prune skipped for %s: %s", entry.name, exc)
    return removed


def _is_frame_detached(frame: Any) -> bool:
    """Best-effort check for detached Playwright frames (safe with test fakes)."""
    is_detached_fn = getattr(frame, "is_detached", None)
    if callable(is_detached_fn):
        try:
            return bool(is_detached_fn())
        except Exception:
            return True
    return False


def _frame_navigated(frame: Any, expected_url: str) -> bool:
    """Return True when a frame's current URL drifted from its extraction URL."""
    current_url = getattr(frame, "url", None)
    if not expected_url or not current_url:
        return False
    return current_url != expected_url


def _frame_usable(frame: Any, expected_url: str) -> bool:
    """Return True when the frame is neither detached nor navigated away."""
    return not _is_frame_detached(frame) and not _frame_navigated(frame, expected_url)


def _is_timeout_error(exc: Exception) -> bool:
    """Detect native or Playwright timeout errors without missing wrapped messages."""
    if isinstance(exc, TimeoutError):
        return True
    if exc.__class__.__name__.lower().endswith("timeouterror"):
        return True
    return "timeout" in str(exc).lower()


_EXTRACTION_SCRIPT = """
({ maxElements, scopeSelector }) => {
  const root = scopeSelector ? document.querySelector(scopeSelector) : document.body;
  if (!root) return [];

  const selector = [
    'button', 'a[href]', 'input', 'select', 'textarea',
    '[role="button"]', '[role="tab"]', '[role="grid"]', '[role="table"]',
    '[role="tabpanel"]', '[role="dialog"]', '[role="region"]',
    'table', 'h1', 'h2', 'h3', '.panel', '.card', '[data-testid]',
    '.x-panel', '.x-panel-header', '.x-panel-header-text', '.x-portlet',
    '.x-fieldset', '.x-fieldset-header', '[class*="widget"]', '[class*="portlet"]',
    '.x-pan-grid-viewer', '.x-grid-panel', '.x-grid3', '.x-treegrid',
    'span.x-panel-header-text', 'div[class*="header"]', 'span[class*="header"]'
  ].join(',');

  const isStableId = (id) =>
    Boolean(id) && !/ext-gen|ext-comp|x-auto-\\d+|ember|react-/i.test(id.trim());

  const cssPath = (el) => {
    if (isStableId(el.id)) return '#' + CSS.escape(el.id);
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.nodeType === 1 && depth < 5) {
      let part = cur.tagName.toLowerCase();
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
        if (siblings.length > 1) {
          part += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
        }
      }
      parts.unshift(part);
      cur = parent;
      depth += 1;
    }
    return parts.join(' > ');
  };

  const getAncestors = (el, maxDepth = 6) => {
    const chain = [];
    let cur = el.parentElement;
    let depth = 0;
    while (cur && cur.nodeType === 1 && depth < maxDepth) {
      const cls = typeof cur.className === 'string' ? cur.className.trim() : '';
      const idPart = cur.id ? `#${cur.id}` : '';
      chain.push(
        `${cur.tagName.toLowerCase()}${idPart}${cls ? '.' + cls.split(/\\s+/).join('.') : ''}`
      );
      cur = cur.parentElement;
      depth += 1;
    }
    return chain;
  };

  const vh = window.innerHeight || 0;
  const vw = window.innerWidth || 0;
  const results = [];
  for (const el of root.querySelectorAll(selector)) {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const isVisible =
      rect.width >= 24 &&
      rect.height >= 16 &&
      style.display !== 'none' &&
      style.visibility !== 'hidden' &&
      Number(style.opacity) !== 0;

    if (!isVisible) continue;

    const text = (el.innerText || '').trim().slice(0, 120);
    const inViewport =
      rect.bottom > 0 && rect.right > 0 && rect.top < vh && rect.left < vw;
    const ariaLabel = el.getAttribute('aria-label') || el.getAttribute('title') || '';
    const role = el.getAttribute('role') || null;
    results.push({
      tag: el.tagName.toLowerCase(),
      role,
      text,
      aria_label: ariaLabel || null,
      data_testid: el.getAttribute('data-testid') || null,
      id: isStableId(el.id) ? el.id : null,
      class_name: typeof el.className === 'string' ? el.className : '',
      ancestors: getAncestors(el),
      css_path: cssPath(el),
      is_visible: true,
      in_viewport: inViewport,
      bbox: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
    });
    if (results.length >= maxElements) break;
  }
  return results;
}
"""


async def _save_page_snapshots(
    page: Page,
    frames: list[Any],
    snapshot_dir: Path,
    route_url: str,
) -> dict[str, Any]:
    """Persist per-frame HTML (and best-effort MHTML) for offline inspection."""
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    frame_records: list[dict[str, Any]] = []

    for idx, frame in enumerate(frames):
        frame_url = getattr(frame, "url", None) or route_url
        frame_name = getattr(frame, "name", None) or ""
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", frame_name).strip("_")
        file_name = f"frame_{idx:02d}_{safe_name}.html" if safe_name else f"frame_{idx:02d}.html"
        out_file = snapshot_dir / file_name

        record: dict[str, Any] = {
            "index": idx,
            "name": frame_name,
            "url": frame_url,
            "is_main": frame == page.main_frame,
            "html_file": None,
            "error": None,
        }
        if _is_frame_detached(frame):
            record["error"] = "frame detached"
            frame_records.append(record)
            continue
        try:
            html = await frame.content()
            out_file.write_text(html, encoding="utf-8")
            record["html_file"] = file_name
            record["bytes"] = len(html.encode("utf-8"))
        except Exception as exc:
            record["error"] = str(exc)
        frame_records.append(record)

    mhtml_file: str | None = None
    context = getattr(page, "context", None)
    if context is not None:
        try:
            cdp = await context.new_cdp_session(page)
            try:
                snap = await cdp.send("Page.captureSnapshot", {"format": "mhtml"})
                data = snap.get("data")
                if data:
                    (snapshot_dir / "page.mhtml").write_text(data, encoding="utf-8")
                    mhtml_file = "page.mhtml"
            finally:
                await cdp.detach()
        except Exception as exc:
            logger.debug("[discovery] MHTML snapshot skipped: %s", exc)

    manifest = {
        "page_url": page.url,
        "mhtml_file": mhtml_file,
        "frames": frame_records,
    }
    (snapshot_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    return manifest


async def inspect_page_elements(
    page: Page,
    *,
    session_id: str,
    thumbnails_dir: Path,
    max_elements: int = 120,
    include_thumbnails: bool = True,
    scope_selector: str | None = None,
    save_snapshots: bool | None = None,
) -> list[ExtractedElement]:
    thumbnails_dir.mkdir(parents=True, exist_ok=True)
    ttl_seconds = _thumbnail_ttl_seconds()
    pruned_thumbnails = _prune_stale_thumbnails(thumbnails_dir, ttl_seconds)
    if pruned_thumbnails:
        logger.info(
            "[discovery] pruned session=%s thumbnails=%d ttl_s=%.0f",
            session_id,
            pruned_thumbnails,
            ttl_seconds or 0.0,
        )

    collected: list[tuple[Any, str, dict[str, Any]]] = []
    route_url = page.url
    frames = list(getattr(page, "frames", []) or [page])
    remaining = max_elements

    for frame in frames:
        if remaining <= 0:
            break
        if _is_frame_detached(frame):
            continue
        try:
            frame_items: list[dict[str, Any]] = await frame.evaluate(
                _EXTRACTION_SCRIPT,
                {"maxElements": remaining, "scopeSelector": scope_selector},
            )
        except Exception:
            continue
        frame_url = getattr(frame, "url", None) or route_url
        for raw in frame_items:
            collected.append((frame, frame_url, raw))
            remaining -= 1
            if remaining <= 0:
                break

    text_counts = Counter(
        raw.get("text", "").strip()
        for _, _, raw in collected
        if raw.get("text", "").strip()
    )
    header_counts = Counter(
        (
            frame_url,
            " ".join((raw.get("text") or "").splitlines()[:1]).strip(),
        )
        for _, frame_url, raw in collected
        if "x-pan-grid-viewer" in (raw.get("class_name") or "")
        and (raw.get("text") or "").strip()
    )

    # Dump raw extracted DOM metadata (including ancestor chains & duplicate text counts)
    try:
        dump_path = thumbnails_dir.parent / "discovery_dom_dump.json"
        dump_items = []
        for _, frame_url, raw in collected:
            t = raw.get("text", "").strip()
            total = text_counts.get(t, 0) if t else 0
            dump_items.append(
                {
                    "frame_url": frame_url,
                    "is_duplicate_text": total > 1,
                    "duplicate_count": total,
                    "is_hidden_duplicate": (not raw.get("is_visible", True)) and total > 1,
                    **raw,
                }
            )
        dump_path.write_text(json.dumps(dump_items, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("[discovery] Failed to write discovery_dom_dump.json: %s", exc)

    should_save_snapshots = (
        _snapshots_enabled() if save_snapshots is None else save_snapshots
    )
    if should_save_snapshots:
        snapshot_dir = thumbnails_dir.parent / "discovery_page_snapshot"
        try:
            await _save_page_snapshots(page, frames, snapshot_dir, route_url)
        except Exception as exc:
            logger.warning("[discovery] Failed to write discovery_page_snapshot: %s", exc)

    # Keep only visible elements for the Discovery UI & thumbnail extraction
    collected = [(f, u, r) for f, u, r in collected if r.get("is_visible", True)]

    elements: list[ExtractedElement] = []
    zero_match_elements = 0
    validation_errors = 0
    screenshot_timeouts = 0
    screenshot_errors = 0

    for idx, (frame, frame_url, raw) in enumerate(collected):
        if not _is_stable_id(raw.get("id")):
            raw = {**raw, "id": None}

        bbox_data = raw["bbox"]
        bbox = BoundingBox(
            x=round(float(bbox_data["x"]), 1),
            y=round(float(bbox_data["y"]), 1),
            width=round(float(bbox_data["width"]), 1),
            height=round(float(bbox_data["height"]), 1),
        )
        fingerprint = f"{session_id}:{frame_url}:{raw['css_path']}:{idx}"
        candidate_id = "el_" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:12]

        ancestors = raw.get("ancestors") or []
        class_name = raw.get("class_name") or ""
        if raw.get("text") and (
            "x-panel" in class_name
            or "x-grid" in class_name
            or "header" in class_name
        ):
            logger.info(
                "[discovery] %s | tag=%s text=%r | class=%r | ancestors=%s",
                candidate_id,
                raw["tag"],
                (raw.get("text") or "")[:60],
                class_name,
                " <- ".join(ancestors),
            )

        header_key = (
            frame_url,
            " ".join((raw.get("text") or "").splitlines()[:1]).strip(),
        )
        dup_count = header_counts.get(header_key, 1) if header_key[1] else 1
        raw_for_locators = {
            **raw,
            "header_duplicate_count": dup_count,
            "duplicate_count": dup_count,
        }
        locators = generate_candidate_locators(raw_for_locators)

        validated_locators = []
        matched_any = False
        had_validation_error = False
        for loc in locators[:2]:
            if not _frame_usable(frame, frame_url):
                validated_locators.append(loc)
                continue
            try:
                res = await validate_locator(frame, loc.strategy, loc.value, highlight=False)
                if res.match_count > 0:
                    matched_any = True
                validated_locators.append(
                    loc.model_copy(update={"match_count": res.match_count, "unique": res.unique})
                )
            except Exception as exc:
                had_validation_error = True
                validation_errors += 1
                logger.debug("[discovery] Locator validation skipped for %s: %s", candidate_id, exc)
                validated_locators.append(loc)

        if validated_locators and not matched_any and not had_validation_error:
            zero_match_elements += 1

        thumb_rel: str | None = None
        if not _frame_usable(frame, frame_url):
            logger.debug(
                "[discovery] Skipping thumbnail for %s: frame detached or navigated",
                candidate_id,
            )
        elif (
            include_thumbnails
            and raw.get("in_viewport")
            and bbox.width >= 24
            and bbox.height >= 16
            and (matched_any or not validated_locators)
        ):
            thumb_file = thumbnails_dir / f"{candidate_id}.png"
            try:
                await frame.locator(raw["css_path"]).first.screenshot(
                    path=str(thumb_file),
                    timeout=600,
                )
                thumb_rel = thumb_file.name
            except Exception as exc:
                if _is_timeout_error(exc):
                    screenshot_timeouts += 1
                else:
                    screenshot_errors += 1
                logger.debug("[discovery] Thumbnail skipped for %s: %s", candidate_id, exc)
                thumb_rel = None

        elements.append(
            ExtractedElement(
                candidate_id=candidate_id,
                tag=raw["tag"],
                role=raw.get("role"),
                text=raw.get("text", ""),
                aria_label=raw.get("aria_label"),
                route_url=route_url,
                bbox=bbox,
                thumbnail_path=thumb_rel,
                locators=validated_locators,
            )
        )

    logger.info(
        "[discovery] summary session=%s total=%d thumbs=%d zero_match=%d val_err=%d thumb_timeout=%d thumb_err=%d",
        session_id,
        len(elements),
        sum(1 for el in elements if el.thumbnail_path),
        zero_match_elements,
        validation_errors,
        screenshot_timeouts,
        screenshot_errors,
    )

    return elements