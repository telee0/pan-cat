from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class LocatorStrategy(str, Enum):
    ROLE = "role"
    LABEL = "label"
    TEXT = "text"
    ATTRIBUTE = "attribute"
    CSS = "css"


class CandidateLocator(BaseModel):
    strategy: LocatorStrategy
    value: str
    score: float = Field(ge=0.0, le=1.0)
    match_count: int = Field(ge=0, default=0)
    unique: bool = False


class NavigationStep(BaseModel):
    action: Literal["click", "wait_for"] = "click"
    locator: CandidateLocator
    description: str = ""


class BoundingBox(BaseModel):
    x: float
    y: float
    width: float
    height: float


class ExtractedElement(BaseModel):
    candidate_id: str
    tag: str
    role: str | None = None
    text: str = ""
    aria_label: str | None = None
    route_url: str
    bbox: BoundingBox
    thumbnail_path: str | None = None
    locators: list[CandidateLocator] = Field(default_factory=list)


class WaitCondition(BaseModel):
    kind: Literal["network_idle", "selector_visible", "selector_hidden", "timeout_ms"] = "network_idle"
    selector: str | None = None
    timeout_ms: int = Field(default=10_000, ge=250, le=120_000)


class DiscoveryTarget(BaseModel):
    target_id: str
    label: str
    route_url: str
    capture_mode: Literal["element", "viewport", "full_page"] = "element"
    primary_locator: CandidateLocator | None = None
    fallback_locators: list[CandidateLocator] = Field(default_factory=list)
    navigation_steps: list[NavigationStep] = Field(default_factory=list)
    wait: WaitCondition = Field(default_factory=WaitCondition)
    notes: str = ""
    reference_thumbnail: str | None = None


class TargetGroup(BaseModel):
    group_id: str
    name: str
    family: str | None = None
    panos_minor: str | None = None
    targets: list[DiscoveryTarget] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExtractRequest(BaseModel):
    session_id: str
    max_elements: int = Field(default=120, ge=1, le=500)
    include_thumbnails: bool = True
    scope_selector: str | None = None


class ExtractResponse(BaseModel):
    session_id: str
    route_url: str
    extracted_at: datetime
    elements: list[ExtractedElement]


class ValidateLocatorRequest(BaseModel):
    session_id: str
    strategy: LocatorStrategy
    value: str
    highlight: bool = True


class ValidateLocatorResponse(BaseModel):
    match_count: int
    unique: bool
    visible_count: int
    sample_texts: list[str] = Field(default_factory=list)


class RecordStepsRequest(BaseModel):
    session_id: str
    action: Literal["start", "stop", "clear"]


class RecordStepsResponse(BaseModel):
    recording: bool
    steps: list[NavigationStep] = Field(default_factory=list)


class SaveTargetsRequest(BaseModel):
    group_id: str
    name: str | None = None
    family: str | None = None
    panos_minor: str | None = None
    targets: list[DiscoveryTarget]
    replace_existing: bool = False