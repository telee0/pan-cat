from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from backend.engine import dom_inspector


class _FakeFrame:
    def __init__(self, url: str = "https://fw.example/ha", name: str = "") -> None:
        self.url = url
        self.name = name

    async def evaluate(self, script: str, arg: dict[str, Any]) -> list[dict[str, Any]]:
        _ = (script, arg)
        return []


class _FakePage:
    def __init__(self, url: str = "https://fw.example/ha") -> None:
        self.url = url
        self.main_frame = _FakeFrame(url=url, name="main")
        self.frames = [self.main_frame]


class TestSnapshotsEnabled:
    @pytest.mark.parametrize("env_val", ["", "0", "false", "FALSE", "no", "off", "random"])
    def test_disabled_by_default_or_falsy_values(
        self, monkeypatch: pytest.MonkeyPatch, env_val: str
    ) -> None:
        if env_val == "":
            monkeypatch.delenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", raising=False)
        else:
            monkeypatch.setenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", env_val)

        assert dom_inspector._snapshots_enabled() is False

    @pytest.mark.parametrize("env_val", ["1", "true", "TRUE", "yes", "on", " ON "])
    def test_enabled_for_truthy_values(
        self, monkeypatch: pytest.MonkeyPatch, env_val: str
    ) -> None:
        monkeypatch.setenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", env_val)

        assert dom_inspector._snapshots_enabled() is True


class TestInspectPageElementsSnapshotGating:
    @pytest.mark.anyio
    async def test_skips_snapshots_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", raising=False)
        page = _FakePage()
        thumbs_dir = tmp_path / "run_1" / "thumbnails"

        with patch.object(
            dom_inspector, "_save_page_snapshots", new_callable=AsyncMock
        ) as save_mock:
            elements = await dom_inspector.inspect_page_elements(
                page,  # type: ignore[arg-type]
                session_id="sess_1",
                thumbnails_dir=thumbs_dir,
                include_thumbnails=False,
            )

        assert elements == []
        save_mock.assert_not_awaited()
        assert (tmp_path / "run_1" / "discovery_dom_dump.json").exists()

    @pytest.mark.anyio
    async def test_saves_snapshots_when_env_enabled(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", "1")
        page = _FakePage()
        thumbs_dir = tmp_path / "run_2" / "thumbnails"
        expected_dir = tmp_path / "run_2" / "discovery_page_snapshot"

        with patch.object(
            dom_inspector, "_save_page_snapshots", new_callable=AsyncMock
        ) as save_mock:
            await dom_inspector.inspect_page_elements(
                page,  # type: ignore[arg-type]
                session_id="sess_2",
                thumbnails_dir=thumbs_dir,
                include_thumbnails=False,
            )

        save_mock.assert_awaited_once_with(
            page,
            page.frames,
            expected_dir,
            page.url,
        )

    @pytest.mark.anyio
    async def test_explicit_save_snapshots_false_overrides_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", "1")
        page = _FakePage()
        thumbs_dir = tmp_path / "run_3" / "thumbnails"

        with patch.object(
            dom_inspector, "_save_page_snapshots", new_callable=AsyncMock
        ) as save_mock:
            await dom_inspector.inspect_page_elements(
                page,  # type: ignore[arg-type]
                session_id="sess_3",
                thumbnails_dir=thumbs_dir,
                include_thumbnails=False,
                save_snapshots=False,
            )

        save_mock.assert_not_awaited()

    @pytest.mark.anyio
    async def test_explicit_save_snapshots_true_overrides_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAN_CAT_SAVE_PAGE_SNAPSHOTS", raising=False)
        page = _FakePage()
        thumbs_dir = tmp_path / "run_4" / "thumbnails"
        expected_dir = tmp_path / "run_4" / "discovery_page_snapshot"

        with patch.object(
            dom_inspector, "_save_page_snapshots", new_callable=AsyncMock
        ) as save_mock:
            await dom_inspector.inspect_page_elements(
                page,  # type: ignore[arg-type]
                session_id="sess_4",
                thumbnails_dir=thumbs_dir,
                include_thumbnails=False,
                save_snapshots=True,
            )

        save_mock.assert_awaited_once_with(
            page,
            page.frames,
            expected_dir,
            page.url,
        )