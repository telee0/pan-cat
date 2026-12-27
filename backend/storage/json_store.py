from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from backend.models.responses import StorageError
from backend.utils.validation import resolve_safe_path

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]


class JsonStore:
    _thread_locks_guard = threading.Lock()
    _thread_locks: dict[str, threading.Lock] = {}

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()

    @classmethod
    def _lock_for(cls, target: Path) -> threading.Lock:
        key = str(target)
        with cls._thread_locks_guard:
            lock = cls._thread_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                cls._thread_locks[key] = lock
            return lock

    def exists(self, relative_path: str | Path) -> bool:
        target = resolve_safe_path(self.base_dir, relative_path)
        return target.is_file()

    def read_json(self, relative_path: str | Path, default: Any = None) -> Any:
        target = resolve_safe_path(self.base_dir, relative_path)
        if not target.exists():
            return default
        try:
            with target.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError(
                f"Failed to read JSON file: {relative_path}",
                context={"path": str(relative_path), "error": str(exc)},
            ) from exc

    def write_json_atomic(self, relative_path: str | Path, payload: Any) -> None:
        target = resolve_safe_path(self.base_dir, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_path = target.with_suffix(target.suffix + ".lock")
        thread_lock = self._lock_for(target)

        with thread_lock:
            lock_fd: int | None = None
            tmp_path: Path | None = None
            try:
                lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
                if fcntl is not None:
                    fcntl.flock(lock_fd, fcntl.LOCK_EX)

                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{target.name}.",
                    suffix=".tmp",
                    dir=str(target.parent),
                )
                tmp_path = Path(tmp_name)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())

                os.replace(tmp_path, target)
                tmp_path = None
            except OSError as exc:
                raise StorageError(
                    f"Failed to write JSON file atomically: {relative_path}",
                    context={"path": str(relative_path), "error": str(exc)},
                ) from exc
            finally:
                if tmp_path is not None and tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                if lock_fd is not None:
                    try:
                        if fcntl is not None:
                            fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    finally:
                        os.close(lock_fd)