from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class StorageConfig(BaseModel):
    root_dir: str = "."
    config_dir: str = "config"
    jobs_dir: str = "jobs"
    logs_dir: str = "logs"
    temp_dir: str = "temp"


class LoggingConfig(BaseModel):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    format: Literal["json", "text"] = "text"
    app_log_file: str = "logs/pan-cat.log"
    max_bytes: int = 10_485_760
    backup_count: int = 5


class RuntimeConfig(BaseModel):
    max_concurrent_jobs: int = Field(default=2, ge=1, le=32)
    max_browser_sessions: int = Field(default=2, ge=1, le=32)
    default_timeout_ms: int = Field(default=15_000, ge=1_000, le=300_000)


class ApplicationConfig(BaseModel):
    app_name: str = "PAN CAT"
    version: str = "0.1.0"
    environment: str = "dev"
    storage: StorageConfig = Field(default_factory=StorageConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)