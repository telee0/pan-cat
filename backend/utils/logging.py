from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from backend.models.config import LoggingConfig

SENSITIVE_KEYS = frozenset(
    {"password", "secret", "token", "session_token", "cookie", "api_key", "authorization"}
)


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("***REDACTED***" if k.lower() in SENSITIVE_KEYS else _redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for attr in ("context", "extra_fields"):
            val = getattr(record, attr, None)
            if isinstance(val, dict):
                setattr(record, attr, _redact_value(val))
        if isinstance(record.args, dict):
            record.args = _redact_value(record.args)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "category": getattr(record, "category", record.name),
            "message": record.getMessage(),
        }
        ctx = getattr(record, "context", None)
        if ctx:
            payload["context"] = _redact_value(ctx)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(config: LoggingConfig, root_dir: Path | None = None) -> None:
    base = (root_dir or Path(".")).resolve()
    log_path = (base / config.app_log_file).resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger("pancat")
    root.setLevel(getattr(logging, config.level))
    root.handlers.clear()

    redactor = RedactingFilter()
    if config.format == "json":
        formatter: logging.Formatter = JsonFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(category)s: %(message)s"
        )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redactor)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=config.max_bytes,
        backupCount=config.backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)

    root.addHandler(stream_handler)
    root.addHandler(file_handler)
    root.propagate = False


class ContextLoggerAdapter(logging.LoggerAdapter):
    def process(self, msg: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        extra = dict(kwargs.get("extra", {}))
        merged_ctx = {**self.extra, **extra.get("context", {})}
        extra["category"] = self.extra.get("category", "application")
        extra["context"] = _redact_value(merged_ctx)
        kwargs["extra"] = extra
        return msg, kwargs


def get_logger(category: str, **context: Any) -> ContextLoggerAdapter:
    base_logger = logging.getLogger(f"pancat.{category}")
    return ContextLoggerAdapter(base_logger, {"category": category, **context})