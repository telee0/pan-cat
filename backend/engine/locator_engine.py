from __future__ import annotations

import re
from typing import Any

from playwright.async_api import Locator, Page

from backend.models.discovery import CandidateLocator, LocatorStrategy, ValidateLocatorResponse

_DYNAMIC_ID_RE = re.compile(
    r"(?:ext-(?:comp|gen)|x-auto-\d+|ember|react-|uuid|random)",
    re.IGNORECASE,
)


def _xpath_literal(value: str) -> str:
    """Return a valid XPath 1.0 string literal safe for single and double quotes."""
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    joined = ", \"'\", ".join(f"'{part}'" for part in parts)
    return f"concat({joined})"


def build_locator(page: Page, strategy: LocatorStrategy, value: str) -> Locator:
    if strategy == LocatorStrategy.ROLE:
        # Format: "role:button|name=Commit" or "role:table"
        parts = value.split("|")
        role_name = parts[0].removeprefix("role:").strip()
        kwargs: dict[str, Any] = {}
        for part in parts[1:]:
            if part.startswith("name="):
                kwargs["name"] = part.removeprefix("name=")
        return page.get_by_role(role_name, **kwargs)  # type: ignore[arg-type]
    if strategy == LocatorStrategy.LABEL:
        return page.get_by_label(value)
    if strategy == LocatorStrategy.TEXT:
        return page.get_by_text(value, exact=False)
    if strategy == LocatorStrategy.ATTRIBUTE:
        expr = value.strip()
        if not (expr.startswith("[") and expr.endswith("]")):
            expr = f"[{expr}]"
        return page.locator(expr)
    return page.locator(value)


def generate_candidate_locators(raw: dict[str, Any]) -> list[CandidateLocator]:
    candidates: list[CandidateLocator] = []
    raw_text = raw.get("text") or ""
    role = (raw.get("role") or "").strip()
    aria_label = (raw.get("aria_label") or "").strip()
    text = " ".join(raw_text.split())
    data_testid = (raw.get("data_testid") or "").strip()
    element_id = (raw.get("id") or "").strip()
    class_name = (raw.get("class_name") or "").strip()
    css_path = (raw.get("css_path") or "").strip()

    if role and aria_label:
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.ROLE,
                value=f"role:{role}|name={aria_label[:80]}",
                score=0.95,
            )
        )
    elif role and text and len(text) <= 80:
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.ROLE,
                value=f"role:{role}|name={text[:80]}",
                score=0.80,
            )
        )
    elif aria_label:
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.LABEL,
                value=aria_label[:100],
                score=0.88,
            )
        )

    if data_testid:
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.ATTRIBUTE,
                value=f'data-testid="{data_testid}"',
                score=0.92,
            )
        )

    if "x-panel-header-text" in class_name and text and len(text) <= 80:
        header_literal = _xpath_literal(text)
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.CSS,
                value=(
                    f"xpath=//*[contains(@class,'x-panel-header-text') "
                    f"and normalize-space(.)={header_literal}]"
                    f"/ancestor::*[.//div[contains(@class,'x-panel-body') "
                    f"or contains(@class,'x-panel-bwrap')]][1]"
                ),
                score=0.91,
            )
        )

    if "x-pan-grid-viewer" in class_name and raw_text and len(text) <= 80:
        lines = raw_text.splitlines()
        first_line = lines[0] if lines else ""
        header_label = " ".join(first_line.split()).strip()
        if header_label and not _looks_dynamic_id(header_label):
            header_literal = _xpath_literal(header_label)
            dup_count = int(
                raw.get("header_duplicate_count") or raw.get("duplicate_count") or 1
            )
            score = 0.90 if dup_count <= 1 else 0.72
            candidates.append(
                CandidateLocator(
                    strategy=LocatorStrategy.CSS,
                    value=(
                        f"xpath=//*[contains(@class,'x-pan-grid-viewer')]"
                        f"[.//*[contains(@class,'x-panel-header-text') "
                        f"and normalize-space(.)={header_literal}]]"
                    ),
                    score=score,
                )
            )

    if element_id and not _looks_dynamic_id(element_id):
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.CSS,
                value=f"#{element_id}",
                score=0.82,
            )
        )

    if text and len(text) <= 80:
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.TEXT,
                value=text,
                score=0.70,
            )
        )

    if css_path:
        is_positional = ":nth-of-type(" in css_path or ":nth-child(" in css_path
        candidates.append(
            CandidateLocator(
                strategy=LocatorStrategy.CSS,
                value=css_path,
                score=0.35 if is_positional else 0.55,
            )
        )

    return sorted(candidates, key=lambda c: c.score, reverse=True)


def _looks_dynamic_id(element_id: str) -> bool:
    if _DYNAMIC_ID_RE.search(element_id):
        return True
    digits = sum(ch.isdigit() for ch in element_id)
    return digits >= 5


async def validate_locator(
    page: Page,
    strategy: LocatorStrategy,
    value: str,
    *,
    highlight: bool = True,
) -> ValidateLocatorResponse:
    locator = build_locator(page, strategy, value)
    count = await locator.count()
    visible_count = 0
    sample_texts: list[str] = []

    limit = min(count, 5)
    for idx in range(limit):
        item = locator.nth(idx)
        try:
            if await item.is_visible():
                visible_count += 1
            txt = " ".join((await item.inner_text(timeout=500)).split())
            if txt:
                sample_texts.append(txt[:120])
        except Exception:
            continue

    if highlight and count > 0:
        first = locator.first
        try:
            await first.scroll_into_view_if_needed(timeout=1500)
            await first.evaluate(
                """el => {
                    const prev = el.style.outline;
                    el.style.outline = '3px solid #f59e0b';
                    setTimeout(() => { el.style.outline = prev; }, 1800);
                }"""
            )
        except Exception:
            pass

    return ValidateLocatorResponse(
        match_count=count,
        unique=(count == 1),
        visible_count=visible_count,
        sample_texts=sample_texts,
    )