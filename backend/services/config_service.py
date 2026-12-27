from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path
from typing import Any

from backend.models.config import ApplicationConfig
from backend.storage.file_store import FileStore
from backend.storage.json_store import JsonStore


class ConfigService:
    CONFIG_REL_PATH = Path("config/application.json")

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = (root_dir or Path(".")).resolve()
        self.file_store = FileStore(self.root_dir)
        self.json_store = JsonStore(self.root_dir)

    def ensure_workspace(self, config: ApplicationConfig) -> list[str]:
        dirs = [
            self.root_dir / config.storage.config_dir,
            self.root_dir / config.storage.config_dir / "profiles",
            self.root_dir / config.storage.jobs_dir,
            self.root_dir / config.storage.logs_dir,
            self.root_dir / config.storage.temp_dir,
        ]
        self.file_store.ensure_directories(dirs)
        return [str(d.relative_to(self.root_dir)) for d in dirs]

    def list_profiles(self) -> list[str]:
        profiles_dir = self.root_dir / self.load_application_config().storage.config_dir / "profiles"
        if not profiles_dir.exists():
            return []
        return sorted(p.stem for p in profiles_dir.glob("*.json") if p.is_file())

    def _folder_stats(self, rel_path: str) -> dict[str, Any]:
        target = (self.root_dir / rel_path).resolve()
        if not target.exists():
            return {
                "path": rel_path,
                "exists": False,
                "writable": False,
                "files": 0,
                "bytes": 0,
            }

        file_count = 0
        total_bytes = 0
        for root, _, files in os.walk(target):
            for name in files:
                fp = Path(root) / name
                try:
                    total_bytes += fp.stat().st_size
                    file_count += 1
                except OSError:
                    pass

        return {
            "path": rel_path,
            "exists": True,
            "writable": os.access(target, os.W_OK),
            "files": file_count,
            "bytes": total_bytes,
        }

    def _check_playwright(self) -> dict[str, Any]:
        package_installed = importlib.util.find_spec("playwright") is not None
        if not package_installed:
            return {
                "ready": False,
                "package_installed": False,
                "chromium_found": False,
                "detail": "playwright package not installed",
            }

        # Check custom PLAYWRIGHT_BROWSERS_PATH or standard OS cache locations
        search_roots: list[Path] = []
        custom_path = os.getenv("PLAYWRIGHT_BROWSERS_PATH")
        if custom_path and custom_path != "0":
            search_roots.append(Path(custom_path))
        search_roots.extend(
            [
                Path.home() / "Library" / "Caches" / "ms-playwright",  # macOS
                Path.home() / ".cache" / "ms-playwright",  # Linux
            ]
        )

        chromium_dir: str | None = None
        for root in search_roots:
            if not root.exists():
                continue
            matches = sorted(root.glob("chromium-*"), reverse=True)
            if matches:
                chromium_dir = str(matches[0].name)
                break

        if chromium_dir:
            return {
                "ready": True,
                "package_installed": True,
                "chromium_found": True,
                "detail": chromium_dir,
            }

        return {
            "ready": False,
            "package_installed": True,
            "chromium_found": False,
            "detail": "Run: playwright install chromium",
        }

    def load_application_config(self) -> ApplicationConfig:
        raw = self.json_store.read_json(self.CONFIG_REL_PATH, default=None)
        if raw is None:
            default_cfg = ApplicationConfig(storage={"root_dir": str(self.root_dir)})
            self.save_application_config(default_cfg)
            return default_cfg
        return ApplicationConfig.model_validate(raw)

    def save_application_config(self, config: ApplicationConfig) -> ApplicationConfig:
        self.ensure_workspace(config)
        self.json_store.write_json_atomic(
            self.CONFIG_REL_PATH,
            config.model_dump(mode="json"),
        )
        return config

    def get_health_summary(self) -> dict[str, Any]:
        config = self.load_application_config()
        managed_dirs = self.ensure_workspace(config)

        tracked_dirs = list(managed_dirs)
        if "artifacts" not in tracked_dirs:
            tracked_dirs.append("artifacts")

        disk = shutil.disk_usage(self.root_dir)
        cfg_path = str(self.CONFIG_REL_PATH)

        return {
            "status": "ok",
            "app": config.app_name,
            "version": config.version,
            "environment": config.environment,
            "storage": "filesystem",
            "directories": managed_dirs,
            "playwright": self._check_playwright(),
            "sources": {
                "app": f"{cfg_path} (app_name, version)",
                "environment": f"{cfg_path} (environment)",
                "storage": "backend/services/config_service.py (hardcoded)",
                "playwright": "backend/services/config_service.py (runtime check)",
            },
            "disk": {
                "total_bytes": disk.total,
                "used_bytes": disk.used,
                "free_bytes": disk.free,
            },
            "folder_usage": [self._folder_stats(d) for d in tracked_dirs],
        }