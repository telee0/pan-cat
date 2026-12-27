from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from backend.engine import dom_inspector
from backend.models.discovery import ValidateLocatorResponse


class _FakeLocator:
    def __init__(self, frame: _FakeFrame, selector: str) -> None:
        self.frame = frame
        self.selector = selector
        self.screenshot_calls: list[dict[str, Any]] = []

    @property
    def first(self) -> _FakeLocator:
        return self

    async def screenshot(self, **kwargs: Any) -> None:
        self.screenshot_calls.append(kwargs)
        path = kwargs.get("path")
        if path:
            Path(path).write_bytes(b"png")


class _FakeFrame:
    def __init__(
        self,
        *,
        url: str,
        name: str,
        items: list[dict[str, Any]],
        detached: bool = False,
        url_after_evaluate: str | None = None,
    ) -> None:
        self.url = url
        self.name = name
        self._items = items
        self._detached = detached
        self._url_after_evaluate = url_after_evaluate
        self.locator_calls: list[str] = []
        self.locators: list[_FakeLocator] = []

    def is_detached(self) -> bool:
        return self._detached

    async def evaluate(self, script: str, arg: dict[str, Any]) -> list[dict[str, Any]]:
        _ = (script, arg)
        if self._url_after_evaluate is not None:
            self.url = self._url_after_evaluate
        return list(self._items)

    def locator(self, selector: str) -> _FakeLocator:
        self.locator_calls.append(selector)
        loc = _FakeLocator(self, selector)
        self.locators.append(loc)
        return loc


class _FakePage:
    def __init__(self, url: str, frames: list[_FakeFrame]) -> None:
        self.url = url
        self.main_frame = frames[0]
        self.frames = frames
        self.locator_calls: list[str] = []

    def locator(self, selector: str) -> _FakeLocator:
        self.locator_calls.append(selector)
        return _FakeLocator(_FakeFrame(url=self.url, name="page", items=[]), selector)


def _sample_grid_item(text: str, css_path: str) -> dict[str, Any]:
    return {
        "tag": "div",
        "role": None,
        "text": text,
        "aria_label": None,
        "data_testid": None,
        "id": "ext-comp-2040",
        "class_name": "x-pan-grid-viewer x-grid-panel",
        "ancestors": ["div.x-panel-bwrap"],
        "css_path": css_path,
        "is_visible": True,
        "in_viewport": True,
        "bbox": {"x": 10.0, "y": 20.0, "width": 600.0, "height": 240.0},
    }


@pytest.mark.anyio
async def test_validate_locator_and_screenshot_stay_on_owning_frame(tmp_path: Path) -> None:
    grid_item = _sample_grid_item("Link Monitoring\nName Status", "div.x-pan-grid-viewer")

    main_frame = _FakeFrame(url="https://fw.example/ha", name="main", items=[])
    ha_frame = _FakeFrame(
        url="https://fw.example/ha/frame",
        name="ha_monitoring",
        items=[grid_item],
    )
    sibling_frame = _FakeFrame(
        url="https://fw.example/ha/other",
        name="sibling",
        items=[],
    )
    page = _FakePage("https://fw.example/ha", [main_frame, ha_frame, sibling_frame])

    validate_targets: list[Any] = []

    async def fake_validate_locator(
        target: Any,
        strategy: Any,
        value: str,
        *,
        highlight: bool = True,
    ) -> ValidateLocatorResponse:
        _ = (strategy, value, highlight)
        validate_targets.append(target)
        return ValidateLocatorResponse(
            match_count=1,
            unique=True,
            visible_count=1,
            sample_texts=["Link Monitoring"],
        )

    thumbs_dir = tmp_path / "run" / "thumbnails"

    with patch.object(
        dom_inspector,
        "validate_locator",
        new=AsyncMock(side_effect=fake_validate_locator),
    ):
        elements = await dom_inspector.inspect_page_elements(
            page,  # type: ignore[arg-type]
            session_id="sess_frame_check",
            thumbnails_dir=thumbs_dir,
            include_thumbnails=True,
            save_snapshots=False,
        )

    assert len(elements) == 1

    # validate_locator must receive ha_frame, never page or sibling frames
    assert validate_targets
    assert all(target is ha_frame for target in validate_targets)
    assert page.locator_calls == []

    # screenshot must run on ha_frame.locator(css_path), not main_frame or sibling_frame
    assert ha_frame.locator_calls == ["div.x-pan-grid-viewer"]
    assert main_frame.locator_calls == []
    assert sibling_frame.locator_calls == []
    assert len(ha_frame.locators[0].screenshot_calls) == 1
    assert elements[0].thumbnail_path is not None
    assert (thumbs_dir / elements[0].thumbnail_path).exists()


@pytest.mark.anyio
async def test_detached_and_navigated_frames_skip_screenshot_without_raising(
    tmp_path: Path,
) -> None:
    detached_frame = _FakeFrame(
        url="https://fw.example/ha/detached",
        name="detached",
        items=[_sample_grid_item("Detached Grid", "div.detached-grid")],
        detached=True,
    )
    navigated_frame = _FakeFrame(
        url="https://fw.example/ha/view-a",
        name="navigated",
        items=[_sample_grid_item("Navigated Grid", "div.navigated-grid")],
    )
    healthy_frame = _FakeFrame(
        url="https://fw.example/ha/stable",
        name="stable",
        items=[_sample_grid_item("Stable Grid", "div.stable-grid")],
    )
    page = _FakePage(
        "https://fw.example/ha",
        [detached_frame, navigated_frame, healthy_frame],
    )

    validated_frames: list[str] = []

    async def fake_validate_locator(
        target: Any,
        strategy: Any,
        value: str,
        *,
        highlight: bool = True,
    ) -> ValidateLocatorResponse:
        _ = (strategy, value, highlight)
        validated_frames.append(target.name)
        if target is navigated_frame:
            # Simulate navigation after extraction recorded frame_url.
            target.url = "https://fw.example/ha/view-b"
        return ValidateLocatorResponse(
            match_count=1,
            unique=True,
            visible_count=1,
            sample_texts=[target.name],
        )

    thumbs_dir = tmp_path / "run" / "thumbnails"

    with patch.object(
        dom_inspector,
        "validate_locator",
        new=AsyncMock(side_effect=fake_validate_locator),
    ):
        elements = await dom_inspector.inspect_page_elements(
            page,  # type: ignore[arg-type]
            session_id="sess_drift_check",
            thumbnails_dir=thumbs_dir,
            include_thumbnails=True,
            save_snapshots=False,
        )

    # Detached frame is skipped during extraction; navigated frame skips screenshot after URL drift.
    assert len(elements) == 2
    by_text = {el.text: el for el in elements}

    assert by_text["Navigated Grid"].thumbnail_path is None
    assert navigated_frame.locator_calls == []
    assert validated_frames.count("navigated") == 1

    assert by_text["Stable Grid"].thumbnail_path is not None
    assert (thumbs_dir / by_text["Stable Grid"].thumbnail_path).exists()
    assert healthy_frame.locator_calls == ["div.stable-grid"]
    assert len(healthy_frame.locators[0].screenshot_calls) == 1

    assert detached_frame.locator_calls == []
    assert all(f != "detached" for f in validated_frames)


def test_prune_stale_thumbnails_deletes_expired_and_skips_others(tmp_path: Path) -> None:
    thumbs_dir = tmp_path / "thumbnails"
    thumbs_dir.mkdir()

    now = time.time()
    ttl_seconds = 3600.0

    expired_thumb = thumbs_dir / "el_0123456789ab.png"
    expired_thumb.write_bytes(b"old-png")
    os.utime(expired_thumb, (now - 7200, now - 7200))

    recent_thumb = thumbs_dir / "el_fedcba987654.png"
    recent_thumb.write_bytes(b"new-png")
    os.utime(recent_thumb, (now - 60, now - 60))

    non_matching_old_png = thumbs_dir / "manual_capture.png"
    non_matching_old_png.write_bytes(b"keep-png")
    os.utime(non_matching_old_png, (now - 7200, now - 7200))

    nested_dir = thumbs_dir / "el_000000000000.png"
    nested_dir.mkdir()
    os.utime(nested_dir, (now - 7200, now - 7200))

    removed = dom_inspector._prune_stale_thumbnails(thumbs_dir, ttl_seconds)

    assert removed == 1
    assert not expired_thumb.exists()
    assert recent_thumb.exists()
    assert non_matching_old_png.exists()
    assert nested_dir.is_dir()


def test_prune_stale_thumbnails_disabled_or_missing_dir(tmp_path: Path) -> None:
    missing_dir = tmp_path / "does_not_exist"
    assert dom_inspector._prune_stale_thumbnails(missing_dir, 60.0) == 0

    thumbs_dir = tmp_path / "thumbnails"
    thumbs_dir.mkdir()
    old_thumb = thumbs_dir / "el_aaaaaaaaaaaaaaaa.png"
    old_thumb.write_bytes(b"old-png")
    old_mtime = time.time() - 86400
    os.utime(old_thumb, (old_mtime, old_mtime))

    assert dom_inspector._prune_stale_thumbnails(thumbs_dir, None) == 0
    assert old_thumb.exists()