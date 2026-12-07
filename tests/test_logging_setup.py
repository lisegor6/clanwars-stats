from __future__ import annotations

import logging

from app.logging_setup import REDACTED, RedactingFilter, redact


def test_redact_covers_headers_tokens_passwords_and_database_urls():
    source = (
        "Authorization: Bearer abc.def token=supersecret password=hunter2 "
        "postgresql+asyncpg://bot:db-pass@database:5432/app"
    )
    result = redact(source)
    assert REDACTED in result
    for secret in ("abc.def", "supersecret", "hunter2", "db-pass"):
        assert secret not in result


def test_logging_filter_redacts_message_args_and_structured_fields():
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "token=%s",
        ("sensitive",),
        None,
    )
    record.database_url = "postgresql://user:pass@db/app"
    assert RedactingFilter().filter(record)
    assert "pass" not in record.database_url
    assert record.getMessage() == f"token={REDACTED}"


import io
import json

from app.logging_setup import JsonFormatter


def test_actual_json_handler_redacts_nested_secrets_and_traceback():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("release-json-test")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        try:
            raise RuntimeError("authorization=Bearer hidden-token password=hidden-password")
        except RuntimeError:
            logger.exception(
                "dispatch_failed",
                extra={
                    "clan_id": 17,
                    "nested": {"password": "nested-secret", "token": "nested-token"},
                },
            )
        result = stream.getvalue()
        assert all(
            secret not in result
            for secret in ("hidden-token", "hidden-password", "nested-secret", "nested-token")
        )
        assert json.loads(result)["clan_id"] == 17
        assert "RuntimeError" in json.loads(result)["exception"]
    finally:
        logger.removeHandler(handler)
