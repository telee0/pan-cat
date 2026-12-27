from __future__ import annotations

import re
import uuid

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def new_id(prefix: str) -> str:
    clean_prefix = validate_identifier(prefix.upper())
    token = uuid.uuid4().hex[:8].upper()
    return f"{clean_prefix}-{token}"


def format_seq_id(prefix: str, seq: int, width: int = 6) -> str:
    clean_prefix = validate_identifier(prefix.upper())
    if seq < 0:
        raise ValueError("Sequence number must be non-negative")
    return f"{clean_prefix}-{seq:0{width}d}"


def validate_identifier(value: str, pattern: re.Pattern[str] = ID_PATTERN) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value