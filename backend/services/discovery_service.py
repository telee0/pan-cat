from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from backend.engine.dom_inspector import inspect_page_elements
from backend.engine.locator_engine import validate_locator
from backend.models.discovery import (
    DiscoveryTarget,
    ExtractRequest,
    ExtractResponse,
    NavigationStep,
    RecordStepsRequest,
    RecordStepsResponse,
    SaveTargetsRequest,
    TargetGroup,
    ValidateLocatorRequest,
    ValidateLocatorResponse,
)
from backend.models.responses import NotFoundError
from backend.utils.identifiers import validate_identifier

logger = logging.getLogger(__name__)

_CLICK_RECORDER_JS = """
() => {
  if (window.__pancatRecorderActive) return;
  window.__pancatRecorderActive = true;
  window.__pancatRecordedClicks = window.__pancatRecordedClicks || [];

  const escapeAttr = (v) => String(v).replace(/\\\\/g, "\\\\\\\\").replace(/"/g, '\\\\"');

  const countCss = (selector) => {
    try {
      return document.querySelectorAll(selector).length;
    } catch {
      return 0;
    }
  };

  window.__pancatClickHandler = (ev) => {
    const el =
      ev.target.closest(
        'button, a, [role="tab"], [role="menuitem"], [role="link"], [role="button"], input, select'
      ) || ev.target;
    if (!el) return;

    const imgEl = el.tagName.toLowerCase() === "img" ? el : el.querySelector("img");
    const text = (el.innerText || el.textContent || "").trim().slice(0, 60);
    const aria = (el.getAttribute("aria-label") || "").trim();
    const id = (el.id || "").trim();
    const testId = (el.getAttribute("data-testid") || "").trim();
    const nameAttr = (el.getAttribute("name") || "").trim();
    const title = (el.getAttribute("title") || imgEl?.getAttribute("title") || "").trim();
    const alt = (imgEl?.getAttribute("alt") || "").trim();
    const rawSrc = (imgEl?.getAttribute("src") || "").trim();
    const srcFile = rawSrc ? rawSrc.split("/").pop().split("?")[0] : "";
    const role = el.getAttribute("role") || el.tagName.toLowerCase();

    let strategy = "css";
    let value = el.tagName.toLowerCase();
    let score = 0.4;
    let matchCount = countCss(value) || 1;
    let unique = matchCount === 1;

    const isVolatileId = /^(ext-gen|ext-comp-|ext-element-|button-|tabpanel-|gridview-|toolbar-|menu-|component-)[\d-]*$/i.test(id);
    const cleanText = text.replace(/\s+/g, " ").trim();

    if (id && !isVolatileId) {
      strategy = "css";
      value = `#${CSS.escape(id)}`;
      score = 0.95;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    } else if ((role === "tab" || role === "menuitem" || role === "button") && cleanText) {
      strategy = "role";
      value = `role:${role}|name=${cleanText.slice(0, 80)}`;
      score = 0.84;
      matchCount = 1;
      unique = false;
    } else if (testId) {
      strategy = "attribute";
      value = `[data-testid="${escapeAttr(testId)}"]`;
      score = 0.92;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    } else if (aria) {
      strategy = "label";
      value = aria;
      score = 0.88;
      matchCount = 1;
      unique = true;
    } else if (nameAttr) {
      strategy = "attribute";
      value = `[name="${escapeAttr(nameAttr)}"]`;
      score = 0.85;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    } else if (title) {
      strategy = "css";
      value = `[title="${escapeAttr(title)}"]`;
      score = 0.8;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    } else if (alt) {
      strategy = "css";
      value = `img[alt="${escapeAttr(alt)}"]`;
      score = 0.8;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    } else if (text) {
      strategy = "text";
      value = text;
      score = 0.7;
      matchCount = 1;
      unique = false;
    } else if (srcFile) {
      strategy = "css";
      value = `img[src*="${escapeAttr(srcFile)}"]`;
      score = 0.62;
      matchCount = countCss(value) || 1;
      unique = matchCount === 1;
    }

    const description = aria || title || alt || text || testId || nameAttr || id || srcFile || role;

    window.__pancatRecordedClicks.push({
      action: "click",
      description,
      locator: {
        strategy,
        value,
        score,
        match_count: matchCount,
        unique,
      },
    });
  };
  document.addEventListener("click", window.__pancatClickHandler, true);
}
"""

_STOP_RECORDER_JS = """
() => {
  if (window.__pancatClickHandler) {
    document.removeEventListener("click", window.__pancatClickHandler, true);
  }
  window.__pancatRecorderActive = false;
  const out = window.__pancatRecordedClicks || [];
  window.__pancatRecordedClicks = [];
  return out;
}
"""


class DiscoveryService:
    def __init__(self, root_dir: Path, browser_service: object) -> None:
        self.root_dir = Path(root_dir)
        self.groups_dir = self.root_dir / "config" / "target_groups"
        self.thumbnails_dir = self.root_dir / "artifacts" / "discovery_thumbs"
        self.reference_thumbnails_dir = self.root_dir / "artifacts" / "reference_thumbs"
        self.groups_dir.mkdir(parents=True, exist_ok=True)
        self.thumbnails_dir.mkdir(parents=True, exist_ok=True)
        self.reference_thumbnails_dir.mkdir(parents=True, exist_ok=True)
        self.browser_service = browser_service
        self._recorded_steps: dict[str, list[NavigationStep]] = {}

    def _group_path(self, group_id: str) -> Path:
        clean_id = validate_identifier(group_id)
        return self.groups_dir / f"{clean_id}.json"

    def resolve_reference_thumbnail(
        self,
        group_id: str,
        reference_thumbnail: str | None,
    ) -> Path | None:
        if not reference_thumbnail:
            return None

        clean_group_id = validate_identifier(group_id)
        ref_path = Path(reference_thumbnail)

        if ref_path.is_absolute() and ref_path.exists():
            return ref_path

        if len(ref_path.parts) > 1:
            for candidate in (
                self.root_dir / ref_path,
                self.reference_thumbnails_dir / ref_path,
            ):
                if candidate.exists():
                    return candidate

        name = Path(ref_path.name).name
        group_baseline = self.reference_thumbnails_dir / clean_group_id / name
        if group_baseline.exists():
            return group_baseline

        discovery_fallback = self.thumbnails_dir / name
        if discovery_fallback.exists():
            return discovery_fallback

        return None

    def _sync_reference_thumbnails(
        self,
        group_id: str,
        targets: list[DiscoveryTarget],
    ) -> None:
        clean_group_id = validate_identifier(group_id)
        group_dst = self.reference_thumbnails_dir / clean_group_id

        for target in targets:
            ref = target.reference_thumbnail
            if not ref:
                continue

            name = Path(ref).name
            dst = group_dst / name
            if dst.exists():
                continue

            src = self.thumbnails_dir / name
            if not src.exists():
                continue

            try:
                group_dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            except OSError as exc:
                logger.debug(
                    "[discovery] Failed to copy reference thumbnail %s for group %s: %s",
                    name,
                    clean_group_id,
                    exc,
                )

    async def extract_elements(self, req: ExtractRequest) -> ExtractResponse:
        page = await self.browser_service.get_session_page(req.session_id)  # type: ignore[attr-defined]
        elements = await inspect_page_elements(
            page,
            session_id=req.session_id,
            thumbnails_dir=self.thumbnails_dir,
            max_elements=req.max_elements,
            include_thumbnails=req.include_thumbnails,
            scope_selector=req.scope_selector,
        )
        return ExtractResponse(
            session_id=req.session_id,
            route_url=page.url,
            extracted_at=datetime.now(timezone.utc),
            elements=elements,
        )

    async def validate(self, req: ValidateLocatorRequest) -> ValidateLocatorResponse:
        page = await self.browser_service.get_session_page(req.session_id)  # type: ignore[attr-defined]
        return await validate_locator(page, req.strategy, req.value, highlight=req.highlight)

    async def record_steps(self, req: RecordStepsRequest) -> RecordStepsResponse:
        if req.action == "clear":
            self._recorded_steps.pop(req.session_id, None)
            return RecordStepsResponse(recording=False, steps=[])

        page = await self.browser_service.get_session_page(req.session_id)  # type: ignore[attr-defined]
        if req.action == "start":
            self._recorded_steps[req.session_id] = []
            await page.evaluate(_CLICK_RECORDER_JS)
            return RecordStepsResponse(recording=True, steps=[])

        raw_clicks = await page.evaluate(_STOP_RECORDER_JS)
        steps = [NavigationStep.model_validate(item) for item in raw_clicks]
        self._recorded_steps[req.session_id] = steps
        return RecordStepsResponse(recording=False, steps=steps)

    def list_groups(self) -> list[TargetGroup]:
        groups: list[TargetGroup] = []
        for path in sorted(self.groups_dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            groups.append(TargetGroup.model_validate(data))
        return groups

    def get_group(self, group_id: str) -> TargetGroup:
        path = self._group_path(group_id)
        if not path.exists():
            raise NotFoundError(f"Target group '{group_id}' not found.")
        return TargetGroup.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def save_targets(self, req: SaveTargetsRequest) -> TargetGroup:
        path = self._group_path(req.group_id)
        if path.exists() and not req.replace_existing:
            existing = TargetGroup.model_validate(json.loads(path.read_text(encoding="utf-8")))
            by_id: dict[str, DiscoveryTarget] = {t.target_id: t for t in existing.targets}
            for t in req.targets:
                by_id[t.target_id] = t
            group = TargetGroup(
                group_id=existing.group_id,
                name=req.name or existing.name,
                family=req.family if req.family is not None else existing.family,
                panos_minor=(
                    req.panos_minor if req.panos_minor is not None else existing.panos_minor
                ),
                targets=list(by_id.values()),
                updated_at=datetime.now(timezone.utc),
            )
        else:
            group = TargetGroup(
                group_id=validate_identifier(req.group_id),
                name=req.name or req.group_id,
                family=req.family,
                panos_minor=req.panos_minor,
                targets=req.targets,
                updated_at=datetime.now(timezone.utc),
            )
        self._sync_reference_thumbnails(group.group_id, group.targets)
        path.write_text(group.model_dump_json(indent=2), encoding="utf-8")
        return group

    def rename_group(
        self,
        group_id: str,
        new_group_id: str | None = None,
        name: str | None = None,
    ) -> TargetGroup:
        old_path = self._group_path(group_id)
        if not old_path.exists():
            raise NotFoundError(f"Target group '{group_id}' not found.")
        existing = TargetGroup.model_validate(json.loads(old_path.read_text(encoding="utf-8")))

        target_id = validate_identifier(new_group_id.strip()) if new_group_id and new_group_id.strip() else existing.group_id
        target_name = name.strip() if name is not None and name.strip() else (
            target_id if target_id != existing.group_id and existing.name == existing.group_id else existing.name
        )

        new_path = self._group_path(target_id)
        if target_id != existing.group_id and new_path.exists():
            raise ValueError(f"Target group '{target_id}' already exists.")

        updated = TargetGroup(
            group_id=target_id,
            name=target_name,
            family=existing.family,
            panos_minor=existing.panos_minor,
            targets=existing.targets,
            updated_at=datetime.now(timezone.utc),
        )
        new_path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        if target_id != existing.group_id:
            if old_path.exists():
                old_path.unlink()
            old_thumbs = self.groups_dir.parent.parent / "artifacts" / "reference_thumbs" / existing.group_id
            new_thumbs = self.groups_dir.parent.parent / "artifacts" / "reference_thumbs" / target_id
            if old_thumbs.exists() and not new_thumbs.exists():
                old_thumbs.rename(new_thumbs)
        return updated

    def delete_group(self, group_id: str) -> dict[str, str]:
        path = self._group_path(group_id)
        if not path.exists():
            raise NotFoundError(f"Target group '{group_id}' not found.")
        path.unlink()
        return {"deleted": group_id}

    def delete_target(self, group_id: str, target_id: str) -> TargetGroup:
        path = self._group_path(group_id)
        if not path.exists():
            raise NotFoundError(f"Target group '{group_id}' not found.")
        existing = TargetGroup.model_validate(json.loads(path.read_text(encoding="utf-8")))
        remaining = [t for t in existing.targets if t.target_id != target_id]
        if len(remaining) == len(existing.targets):
            raise NotFoundError(f"Target '{target_id}' not found in group '{group_id}'.")
        group = TargetGroup(
            group_id=existing.group_id,
            name=existing.name,
            family=existing.family,
            panos_minor=existing.panos_minor,
            targets=remaining,
            updated_at=datetime.now(timezone.utc),
        )
        path.write_text(group.model_dump_json(indent=2), encoding="utf-8")
        return group