from __future__ import annotations

from pathlib import Path
from backend.models.responses import ValidationError


def resolve_safe_path(base_dir: Path, relative_path: str | Path) -> Path:
    base_resolved = base_dir.resolve()
    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValidationError(
            "Invalid path: traversal or absolute path is not allowed",
            context={"path": str(relative_path)},
        )
    candidate = (base_resolved / rel).resolve()
    if candidate != base_resolved and base_resolved not in candidate.parents:
        raise ValidationError(
            "Invalid path: target escapes base directory",
            context={"path": str(relative_path)},
        )
    return candidate