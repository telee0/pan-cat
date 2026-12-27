from __future__ import annotations

from pathlib import Path

from backend.models.discovery import DiscoveryTarget
from backend.services.discovery_service import DiscoveryService


def _make_target(target_id: str, label: str, reference_thumbnail: str | None) -> DiscoveryTarget:
    return DiscoveryTarget(
        target_id=target_id,
        label=label,
        route_url="https://192.0.2.11/?#dashboard::vsys1",
        capture_mode="element",
        primary_locator={
            "strategy": "css",
            "value": "div.x-panel",
            "score": 0.9,
            "match_count": 1,
            "unique": True,
        },
        reference_thumbnail=reference_thumbnail,
    )


def test_sync_reference_thumbnails_copies_once_and_skips_missing(tmp_path: Path) -> None:
    service = DiscoveryService(root_dir=tmp_path, browser_service=object())
    group_id = "pa-5410-43-audit"

    src_one = service.thumbnails_dir / "el_111111111111.png"
    src_two = service.thumbnails_dir / "el_222222222222.png"
    src_one.write_bytes(b"v1-discovery")
    src_two.write_bytes(b"v2-discovery")

    targets = [
        _make_target("t1", "general-information", "el_111111111111.png"),
        _make_target("t2", "high-availability", "el_222222222222.png"),
        _make_target("t3", "licenses", "el_999999999999.png"),
        _make_target("t4", "empty", None),
    ]

    service._sync_reference_thumbnails(group_id, targets)

    dst_one = service.reference_thumbnails_dir / group_id / "el_111111111111.png"
    dst_two = service.reference_thumbnails_dir / group_id / "el_222222222222.png"
    dst_missing = service.reference_thumbnails_dir / group_id / "el_999999999999.png"

    assert dst_one.read_bytes() == b"v1-discovery"
    assert dst_two.read_bytes() == b"v2-discovery"
    assert not dst_missing.exists()

    # Mutate discovery thumbnail and re-sync: existing baseline must NOT be overwritten.
    src_one.write_bytes(b"v1-mutated")
    service._sync_reference_thumbnails(group_id, targets)
    assert dst_one.read_bytes() == b"v1-discovery"


def test_resolve_reference_thumbnail_fallback_order(tmp_path: Path) -> None:
    service = DiscoveryService(root_dir=tmp_path, browser_service=object())
    group_id = "pa-5580-120-audit"
    filename = "el_abcdef123456.png"

    discovery_file = service.thumbnails_dir / filename
    group_baseline_file = service.reference_thumbnails_dir / group_id / filename
    explicit_rel_file = tmp_path / "artifacts" / "custom_baselines" / filename

    discovery_file.write_bytes(b"discovery")
    # 1. Falls back to discovery_thumbs when no baseline exists yet.
    assert service.resolve_reference_thumbnail(group_id, filename) == discovery_file

    # 2. Prefers group-scoped reference_thumbs/<group_id>/ over discovery_thumbs.
    group_baseline_file.parent.mkdir(parents=True, exist_ok=True)
    group_baseline_file.write_bytes(b"group-baseline")
    assert service.resolve_reference_thumbnail(group_id, filename) == group_baseline_file

    # 3. Prefers explicit relative path under root_dir when provided.
    explicit_rel_file.parent.mkdir(parents=True, exist_ok=True)
    explicit_rel_file.write_bytes(b"explicit-baseline")
    rel_ref = str(Path("artifacts") / "custom_baselines" / filename)
    assert service.resolve_reference_thumbnail(group_id, rel_ref) == explicit_rel_file

    # 4. Returns None for missing or empty references.
    assert service.resolve_reference_thumbnail(group_id, "el_000000000000.png") is None
    assert service.resolve_reference_thumbnail(group_id, None) is None