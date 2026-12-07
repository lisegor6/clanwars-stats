from __future__ import annotations

import json
import logging
import re
from typing import Any

REDACTED = "[REDACTED]"
SECRET_PATTERNS = (
    re.compile(r"(?i)(/bot)\d+:[A-Za-z0-9_-]+"),
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+"),
    re.compile(r"(?i)((?:token|password|secret|api[_-]?key)[\"']?\s*[:=]\s*[\"']?)[^\s,;\"']+"),
    re.compile(r"(?i)(postgres(?:ql)?(?:\+asyncpg)?://[^:\s]+:)[^@\s]+(@)"),
)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: REDACTED
            if re.search(r"(?i)token|password|secret|api[_-]?key|authorization", str(key))
            else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if not isinstance(value, str):
        return value
    result = value
    for pattern in SECRET_PATTERNS:
        if pattern.groups == 2:
            result = pattern.sub(rf"\1{REDACTED}\2", result)
        else:
            result = pattern.sub(rf"\1{REDACTED}", result)
    return result


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        for key, value in tuple(record.__dict__.items()):
            if isinstance(value, str):
                record.__dict__[key] = redact(value)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        standard = logging.LogRecord("", 0, "", 0, "", (), None).__dict__
        event = {
            key: value
            for key, value in record.__dict__.items()
            if key not in standard and key not in {"message", "asctime"}
        }
        event.update(level=record.levelname, logger=record.name, event=record.getMessage())
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
        # Redact after serialization so traceback and nested values are covered.
        return json.dumps(redact(event), ensure_ascii=False, default=str)


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    root = logging.getLogger()
    redactor = RedactingFilter()
    for handler in root.handlers:
        handler.addFilter(redactor)
        handler.setFormatter(JsonFormatter())
