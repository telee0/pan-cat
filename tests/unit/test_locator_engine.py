from __future__ import annotations

from typing import Any

import pytest

from backend.engine.locator_engine import (
    _xpath_literal,
    build_locator,
    generate_candidate_locators,
    validate_locator,
)
from backend.models.discovery import LocatorStrategy


class _FakeLocator:
    def __init__(
        self,
        kind: str,
        target: Any,
        kwargs: dict[str, Any] | None = None,
        *,
        items: list[_FakeItem] | None = None,
    ) -> None:
        self.kind = kind
        self.target = target
        self.kwargs = kwargs or {}
        self._items = items or []
        self.scrolled = False
        self.evaluated = 0

    async def count(self) -> int:
        return len(self._items)

    def nth(self, idx: int) -> _FakeItem:
        return self._items[idx]

    @property
    def first(self) -> _FakeLocator:
        return self

    async def scroll_into_view_if_needed(self, timeout: int = 1500) -> None:
        _ = timeout
        self.scrolled = True

    async def evaluate(self, script: str) -> None:
        _ = script
        self.evaluated += 1


class _FakeItem:
    def __init__(self, text: str, *, visible: bool = True) -> None:
        self._text = text
        self._visible = visible

    async def is_visible(self) -> bool:
        return self._visible

    async def inner_text(self, timeout: int = 500) -> str:
        _ = timeout
        return self._text


class _FakePage:
    def __init__(self, locator_factory: Any = None) -> None:
        self.calls: list[tuple[str, Any, dict[str, Any]]] = []
        self._locator_factory = locator_factory or (
            lambda kind, target, kwargs: _FakeLocator(kind, target, kwargs)
        )

    def get_by_role(self, role: str, **kwargs: Any) -> _FakeLocator:
        self.calls.append(("role", role, kwargs))
        return self._locator_factory("role", role, kwargs)

    def get_by_label(self, value: str, **kwargs: Any) -> _FakeLocator:
        self.calls.append(("label", value, kwargs))
        return self._locator_factory("label", value, kwargs)

    def get_by_text(self, value: str, **kwargs: Any) -> _FakeLocator:
        self.calls.append(("text", value, kwargs))
        return self._locator_factory("text", value, kwargs)

    def locator(self, selector: str, **kwargs: Any) -> _FakeLocator:
        self.calls.append(("locator", selector, kwargs))
        return self._locator_factory("locator", selector, kwargs)


class TestXpathLiteral:
    def test_plain_string_uses_single_quotes(self) -> None:
        assert _xpath_literal("Link Monitoring") == "'Link Monitoring'"

    def test_single_quote_uses_double_quotes(self) -> None:
        assert _xpath_literal("HA's Grid") == '"HA\'s Grid"'

    def test_double_quote_uses_single_quotes(self) -> None:
        assert _xpath_literal('Grid "A"') == '\'Grid "A"\''

    def test_both_quotes_uses_xpath_concat(self) -> None:
        expr = _xpath_literal("""A's "B" Grid""")
        assert expr == """concat('A', "'", 's "B" Grid')"""


class TestBuildLocator:
    def test_role_with_name(self) -> None:
        page = _FakePage()
        loc = build_locator(page, LocatorStrategy.ROLE, "role:button|name=Commit")  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("role", "button", {"name": "Commit"})]

    def test_role_without_name(self) -> None:
        page = _FakePage()
        loc = build_locator(page, LocatorStrategy.ROLE, "role:table")  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("role", "table", {})]

    def test_label(self) -> None:
        page = _FakePage()
        loc = build_locator(page, LocatorStrategy.LABEL, "HA Peer IP")  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("label", "HA Peer IP", {})]

    def test_text(self) -> None:
        page = _FakePage()
        loc = build_locator(page, LocatorStrategy.TEXT, "Link Monitoring")  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("text", "Link Monitoring", {"exact": False})]

    def test_attribute(self) -> None:
        page = _FakePage()
        loc = build_locator(page, LocatorStrategy.ATTRIBUTE, 'data-testid="commit-btn"')  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("locator", '[data-testid="commit-btn"]', {})]

    def test_xpath_value_passed_through_css_strategy(self) -> None:
        page = _FakePage()
        xpath_val = (
            "xpath=//*[contains(@class,'x-pan-grid-viewer')]"
            "[.//*[contains(@class,'x-panel-header-text') "
            "and normalize-space(.)='Link Monitoring']]"
        )

        loc = build_locator(page, LocatorStrategy.CSS, xpath_val)  # type: ignore[arg-type]

        assert isinstance(loc, _FakeLocator)
        assert page.calls == [("locator", xpath_val, {})]


class TestGenerateCandidateLocators:
    def test_x_pan_grid_viewer_header_scoped_locator(self) -> None:
        raw = {
            "role": "",
            "aria_label": "",
            "text": "Link Monitoring\nName Status",
            "data_testid": "",
            "id": "ext-comp-2040",
            "class_name": "x-panel lightgrey x-pan-grid-viewer x-grid-panel",
            "css_path": "div.x-panel > div.x-panel-bwrap",
        }

        locators = generate_candidate_locators(raw)
        xpath_candidates = [
            c for c in locators if str(c.value).startswith("xpath=")
        ]

        assert len(xpath_candidates) == 1
        assert xpath_candidates[0].score == pytest.approx(0.90)
        assert xpath_candidates[0].strategy == LocatorStrategy.CSS
        assert "contains(@class,'x-pan-grid-viewer')" in xpath_candidates[0].value
        assert "normalize-space(.)='Link Monitoring'" in xpath_candidates[0].value
        assert not xpath_candidates[0].value.endswith("[1]")
        assert "ext-comp-2040" not in xpath_candidates[0].value

    def test_x_pan_grid_viewer_penalizes_duplicate_header_score(self) -> None:
        raw = {
            "text": "Link Monitoring\nName Status",
            "class_name": "x-pan-grid-viewer",
            "css_path": "",
            "header_duplicate_count": 2,
        }

        locators = generate_candidate_locators(raw)
        xpath_candidate = next(
            c for c in locators if str(c.value).startswith("xpath=")
        )

        assert xpath_candidate.score == pytest.approx(0.72)
        assert not xpath_candidate.value.endswith("[1]")

    def test_x_pan_grid_viewer_escapes_apostrophe_in_header(self) -> None:
        raw = {
            "text": "Peer's Link Monitoring",
            "class_name": "x-pan-grid-viewer",
            "css_path": "",
        }

        locators = generate_candidate_locators(raw)
        xpath_candidates = [
            c for c in locators if str(c.value).startswith("xpath=")
        ]

        assert len(xpath_candidates) == 1
        assert (
            'normalize-space(.)="Peer\'s Link Monitoring"'
            in xpath_candidates[0].value
        )

    def test_x_pan_grid_viewer_skips_dynamic_header_label(self) -> None:
        raw = {
            "text": "ext-comp-2040",
            "id": "ext-comp-2040",
            "class_name": "x-pan-grid-viewer",
            "css_path": "",
        }

        locators = generate_candidate_locators(raw)
        assert not any(str(c.value).startswith("xpath=") for c in locators)
        assert not any("#ext-comp-2040" == c.value for c in locators)

    def test_x_panel_header_text_ancestor_locator(self) -> None:
        raw = {
            "text": "Path Monitoring",
            "class_name": "x-panel-header-text",
            "css_path": "",
        }

        locators = generate_candidate_locators(raw)
        header_loc = next(
            c for c in locators if str(c.value).startswith("xpath=")
        )

        assert header_loc.score == pytest.approx(0.91)
        assert "x-panel-header-text" in header_loc.value
        assert "x-panel-body" in header_loc.value
        assert "x-panel-bwrap" in header_loc.value

    def test_scores_and_sorts_candidates_descending(self) -> None:
        raw = {
            "role": "button",
            "aria_label": "Commit Config",
            "text": "Commit",
            "data_testid": "commit-btn",
            "id": "commit_stable_id",
            "class_name": "x-btn-text",
            "css_path": "div:nth-of-type(2) > button",
        }

        locators = generate_candidate_locators(raw)
        scores = [c.score for c in locators]

        assert scores == sorted(scores, reverse=True)
        assert locators[0].strategy == LocatorStrategy.ROLE
        assert locators[0].value == "role:button|name=Commit Config"

        css_positional = next(c for c in locators if c.value == raw["css_path"])
        assert css_positional.score == pytest.approx(0.35)

    def test_ignores_dynamic_element_ids(self) -> None:
        for dynamic_id in ("ext-comp-2040", "ext-gen2206", "x-auto-12", "item-12345"):
            raw = {"id": dynamic_id, "css_path": ""}
            locators = generate_candidate_locators(raw)
            assert locators == []


class TestValidateLocator:
    @pytest.mark.anyio
    async def test_unique_visible_match_and_highlight(self) -> None:
        created: list[_FakeLocator] = []

        def factory(kind: str, target: Any, kwargs: dict[str, Any]) -> _FakeLocator:
            loc = _FakeLocator(
                kind,
                target,
                kwargs,
                items=[_FakeItem("Link\n  Monitoring", visible=True)],
            )
            created.append(loc)
            return loc

        page = _FakePage(factory)
        res = await validate_locator(
            page,  # type: ignore[arg-type]
            LocatorStrategy.TEXT,
            "Link Monitoring",
            highlight=True,
        )

        assert res.match_count == 1
        assert res.unique is True
        assert res.visible_count == 1
        assert res.sample_texts == ["Link Monitoring"]
        assert created[0].scrolled is True
        assert created[0].evaluated == 1

    @pytest.mark.anyio
    async def test_duplicate_grid_matches_are_non_unique(self) -> None:
        def factory(kind: str, target: Any, kwargs: dict[str, Any]) -> _FakeLocator:
            return _FakeLocator(
                kind,
                target,
                kwargs,
                items=[
                    _FakeItem("Link Monitoring", visible=True),
                    _FakeItem("Link Monitoring", visible=True),
                ],
            )

        page = _FakePage(factory)
        res = await validate_locator(
            page,  # type: ignore[arg-type]
            LocatorStrategy.CSS,
            (
                "xpath=//*[contains(@class,'x-pan-grid-viewer')]"
                "[.//*[contains(@class,'x-panel-header-text') "
                "and normalize-space(.)='Link Monitoring']]"
            ),
            highlight=False,
        )

        assert res.match_count == 2
        assert res.unique is False
        assert res.visible_count == 2

    @pytest.mark.anyio
    async def test_duplicate_matches_cap_samples_and_skip_highlight_when_disabled(self) -> None:
        items = [
            _FakeItem("Grid 1", visible=True),
            _FakeItem("Hidden Grid", visible=False),
            _FakeItem("Grid 3", visible=True),
            _FakeItem("Grid 4", visible=True),
            _FakeItem("Grid 5", visible=True),
            _FakeItem("Grid 6 (beyond cap)", visible=True),
        ]
        created: list[_FakeLocator] = []

        def factory(kind: str, target: Any, kwargs: dict[str, Any]) -> _FakeLocator:
            loc = _FakeLocator(kind, target, kwargs, items=items)
            created.append(loc)
            return loc

        page = _FakePage(factory)
        res = await validate_locator(
            page,  # type: ignore[arg-type]
            LocatorStrategy.CSS,
            ".x-pan-grid-viewer",
            highlight=False,
        )

        assert res.match_count == 6
        assert res.unique is False
        assert res.visible_count == 4
        assert len(res.sample_texts) == 5
        assert res.sample_texts == ["Grid 1", "Hidden Grid", "Grid 3", "Grid 4", "Grid 5"]
        assert created[0].scrolled is False
        assert created[0].evaluated == 0

    @pytest.mark.anyio
    async def test_zero_matches_returns_non_unique_and_no_highlight(self) -> None:
        created: list[_FakeLocator] = []

        def factory(kind: str, target: Any, kwargs: dict[str, Any]) -> _FakeLocator:
            loc = _FakeLocator(kind, target, kwargs, items=[])
            created.append(loc)
            return loc

        page = _FakePage(factory)
        res = await validate_locator(
            page,  # type: ignore[arg-type]
            LocatorStrategy.CSS,
            "xpath=//*[contains(@class,'x-pan-grid-viewer')]",
            highlight=True,
        )

        assert res.match_count == 0
        assert res.unique is False
        assert res.visible_count == 0
        assert res.sample_texts == []
        assert created[0].scrolled is False
        assert created[0].evaluated == 0