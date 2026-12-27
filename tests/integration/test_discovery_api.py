from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models.discovery import (
    CandidateLocator,
    DiscoveryTarget,
    ExtractRequest,
    LocatorStrategy,
    SaveTargetsRequest,
    ValidateLocatorRequest,
)
from backend.models.responses import NotFoundError
from backend.services.discovery_service import DiscoveryService


@dataclass
class _FakeLocator:
    page: "_FakePage"
    selector_desc: str
    matches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def first(self) -> "_FakeLocator":
        return self

    def nth(self, idx: int) -> "_FakeLocator":
        return _FakeLocator(self.page, self.selector_desc, self.matches[idx : idx + 1])

    async def count(self) -> int:
        return len(self.matches)

    async def is_visible(self) -> bool:
        return bool(self.matches)

    async def inner_text(self, timeout: int = 500) -> str:
        if not self.matches:
            return ""
        return str(self.matches[0].get("text", ""))

    async def scroll_into_view_if_needed(self, timeout: int = 1500) -> None:
        self.page.scrolled_selectors.append(self.selector_desc)

    async def evaluate(self, _script: str) -> None:
        self.page.highlighted_selectors.append(self.selector_desc)

    async def screenshot(self, *, path: str, timeout: int = 1500) -> None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        # Minimal valid 1x1 PNG header/payload for test assertions
        out.write_bytes(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
            b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00"
            b"\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U\x00\x00"
            b"\x00\x00IEND\xaeB`\x82"
        )


class _FakePage:
    def __init__(self, url: str = "[https://10.0.0.1/php/ztp_gate.php#policies](https://10.0.0.1/php/ztp_gate.php#policies)") -> None:
        self.url = url
        self.scrolled_selectors: list[str] = []
        self.highlighted_selectors: list[str] = []
        self._dom_items = [
            {
                "tag": "table",
                "role": "grid",
                "text": "Security Policy Rules",
                "aria_label": "Security Rules Grid",
                "data_testid": "sec-rules-grid",
                "id": "rules-table",
                "css_path": "#rules-table",
                "bbox": {"x": 20, "y": 120, "width": 960, "height": 420},
                "in_viewport": True,
            },
            {
                "tag": "button",
                "role": "button",
                "text": "Commit",
                "aria_label": "Commit Changes",
                "data_testid": None,
                "id": "ext-gen-99123",
                "css_path": "div.header > button:nth-of-type(1)",
                "bbox": {"x": 850, "y": 24, "width": 90, "height": 34},
            },
        ]

    async def evaluate(self, _script: str, _arg: Any = None) -> list[dict[str, Any]]:
        return self._dom_items

    def locator(self, selector: str) -> _FakeLocator:
        if selector == "#rules-table":
            return _FakeLocator(self, selector, [self._dom_items[0]])
        if "button" in selector:
            return _FakeLocator(self, selector, [self._dom_items[1]])
        return _FakeLocator(self, selector, [])

    def get_by_role(self, role: str, **kwargs: Any) -> _FakeLocator:
        name = kwargs.get("name")
        if role == "grid" or name == "Security Rules Grid":
            return _FakeLocator(self, f"role:{role}", [self._dom_items[0]])
        if role == "button" and name == "Commit Changes":
            return _FakeLocator(self, f"role:{role}", [self._dom_items[1]])
        return _FakeLocator(self, f"role:{role}", [])

    def get_by_label(self, value: str) -> _FakeLocator:
        if "Security" in value:
            return _FakeLocator(self, f"label:{value}", [self._dom_items[0]])
        return _FakeLocator(self, f"label:{value}", [])

    def get_by_text(self, value: str, exact: bool = False) -> _FakeLocator:
        matches = [item for item in self._dom_items if value.lower() in item["text"].lower()]
        return _FakeLocator(self, f"text:{value}", matches)


class _FakeBrowserService:
    def __init__(self, sessions: dict[str, _FakePage] | None = None) -> None:
        self.sessions = sessions or {"sess-1": _FakePage()}

    async def get_session_page(self, session_id: str) -> _FakePage:
        if session_id not in self.sessions:
            raise NotFoundError(f"Session '{session_id}' not found.")
        return self.sessions[session_id]


def _sample_target(target_id: str = "t-security-rules", label: str = "security-rules") -> DiscoveryTarget:
    return DiscoveryTarget(
        target_id=target_id,
        label=label,
        route_url="[https://10.0.0.1/php/ztp_gate.php#policies](https://10.0.0.1/php/ztp_gate.php#policies)",
        capture_mode="element",
        primary_locator=CandidateLocator(
            strategy=LocatorStrategy.ROLE,
            value="role:grid|name=Security Rules Grid",
            score=0.95,
            match_count=1,
            unique=True,
        ),
        notes="Wait for grid rows to render",
    )


def test_discovery_service_save_merge_and_replace(tmp_path: Path) -> None:
    svc = DiscoveryService(root_dir=tmp_path, browser_service=_FakeBrowserService())

    created = svc.save_targets(
        SaveTargetsRequest(
            group_id="pa-5580-audit",
            name="PA-5580 Audit Pack",
            family="PA-5580",
            panos_minor="11.1",
            targets=[_sample_target("t-1", "security-rules")],
        )
    )
    assert created.group_id == "pa-5580-audit"
    assert created.family == "PA-5580"
    assert [t.target_id for t in created.targets] == ["t-1"]

    # Upsert/merge adds t-2 without losing t-1
    merged = svc.save_targets(
        SaveTargetsRequest(
            group_id="pa-5580-audit",
            targets=[_sample_target("t-2", "ha-status")],
            replace_existing=False,
        )
    )
    assert [t.target_id for t in merged.targets] == ["t-1", "t-2"]
    assert merged.name == "PA-5580 Audit Pack"

    # Replace overwrites existing target list
    replaced = svc.save_targets(
        SaveTargetsRequest(
            group_id="pa-5580-audit",
            targets=[_sample_target("t-3", "interfaces")],
            replace_existing=True,
        )
    )
    assert [t.target_id for t in replaced.targets] == ["t-3"]

    assert [g.group_id for g in svc.list_groups()] == ["pa-5580-audit"]
    assert svc.get_group("pa-5580-audit").targets[0].label == "interfaces"

    with pytest.raises(NotFoundError):
        svc.get_group("missing-group")


def test_discovery_service_extract_and_validate_with_fake_page(tmp_path: Path) -> None:
    page = _FakePage()
    svc = DiscoveryService(
        root_dir=tmp_path,
        browser_service=_FakeBrowserService({"sess-lab": page}),
    )

    extracted = asyncio.run(
        svc.extract_elements(
            ExtractRequest(
                session_id="sess-lab",
                max_elements=20,
                include_thumbnails=True,
            )
        )
    )
    assert extracted.session_id == "sess-lab"
    assert len(extracted.elements) == 2
    assert extracted.elements[0].thumbnail_path is not None
    thumb_file = svc.thumbnails_dir / extracted.elements[0].thumbnail_path
    assert thumb_file.exists()
    assert thumb_file.read_bytes().startswith(b"\x89PNG")

    validated = asyncio.run(
        svc.validate(
            ValidateLocatorRequest(
                session_id="sess-lab",
                strategy=LocatorStrategy.ROLE,
                value="role:grid|name=Security Rules Grid",
                highlight=True,
            )
        )
    )
    assert validated.match_count == 1
    assert validated.unique is True
    assert page.highlighted_selectors == ["role:grid"]


def test_discovery_groups_api_lifecycle_and_thumbnails(tmp_path: Path) -> None:
    app = create_app(root_dir=tmp_path)
    fake_page = _FakePage()
    browser_svc = _FakeBrowserService({"sess-api": fake_page})
    discovery_svc = DiscoveryService(root_dir=tmp_path, browser_service=browser_svc)

    with TestClient(app) as client:
        # Override after lifespan startup so DiscoveryService uses the fake browser service
        app.state.browser_service = browser_svc
        app.state.discovery_service = discovery_svc

        # Initially empty
        res = client.get("/api/discovery/groups")
        assert res.status_code == 200
        assert res.json()["data"] == []

        # Save targets into a model-scoped group
        payload = {
            "group_id": "pa-5580-audit",
            "name": "PA-5580 Baseline",
            "family": "PA-5580",
            "panos_minor": "11.1",
            "targets": [_sample_target("t-rules", "security-rules").model_dump()],
        }
        save_res = client.post("/api/discovery/groups/targets", json=payload)
        assert save_res.status_code == 200
        saved = save_res.json()["data"]
        assert saved["group_id"] == "pa-5580-audit"
        assert saved["family"] == "PA-5580"
        assert len(saved["targets"]) == 1

        # List & fetch single group
        list_res = client.get("/api/discovery/groups")
        assert list_res.status_code == 200
        assert len(list_res.json()["data"]) == 1

        get_res = client.get("/api/discovery/groups/pa-5580-audit")
        assert get_res.status_code == 200
        assert get_res.json()["data"]["targets"][0]["label"] == "security-rules"

        # Missing group returns structured error
        missing_res = client.get("/api/discovery/groups/does-not-exist")
        assert missing_res.status_code == 404
        assert missing_res.json()["success"] is False

        # Extract + serve generated PNG thumbnail
        ext_res = client.post(
            "/api/discovery/extract",
            json={"session_id": "sess-api", "include_thumbnails": True, "max_elements": 10},
        )
        assert ext_res.status_code == 200
        elements = ext_res.json()["data"]["elements"]
        thumb_name = elements[0]["thumbnail_path"]
        assert thumb_name

        thumb_res = client.get(f"/api/discovery/thumbnails/{thumb_name}")
        assert thumb_res.status_code == 200
        assert thumb_res.headers["content-type"].startswith("image/png")
        assert thumb_res.content.startswith(b"\x89PNG")

        # Validate endpoint
        val_res = client.post(
            "/api/discovery/validate",
            json={
                "session_id": "sess-api",
                "strategy": "role",
                "value": "role:button|name=Commit Changes",
                "highlight": True,
            },
        )
        assert val_res.status_code == 200
        assert val_res.json()["data"]["unique"] is True