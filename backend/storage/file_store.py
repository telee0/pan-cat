from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable

from backend.models.responses import StorageError
from backend.utils.validation import resolve_safe_path


class FileStore:
    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def ensure_directories(self, dirs: Iterable[Path]) -> None:
        try:
            self.root_dir.mkdir(parents=True, exist_ok=True)
            for directory in dirs:
                directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(
                "Failed to initialize storage directories",
                context={"error": str(exc)},
            ) from exc

    def resolve_safe_path(self, base: Path, relative_path: str | Path) -> Path:
        return resolve_safe_path(base, relative_path)

    def sha256_file(self, path: Path) -> str:
        try:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    digest.update(chunk)
            return digest.hexdigest()
        except OSError as exc:
            raise StorageError(
                "Failed to compute SHA-256 checksum",
                context={"file": str(path), "error": str(exc)},
            ) from exc