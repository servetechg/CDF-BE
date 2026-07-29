"""Tests for the logging framework. See Docs/Plans/05-observability-logging.md."""

from __future__ import annotations

import json
import logging as stdlib_logging

import app.infra.logging as logmod
import pytest
from app.config import settings
from structlog.contextvars import merge_contextvars
from structlog.testing import capture_logs


@pytest.fixture(autouse=True)
def _reset_configured_flag(monkeypatch: pytest.MonkeyPatch):
    """`configure_logging()` is a module-level singleton; force a fresh
    configuration for each test so settings monkeypatches actually take effect."""
    monkeypatch.setattr(logmod, "_configured", False)
    yield
    monkeypatch.setattr(logmod, "_configured", False)
    stdlib_logging.getLogger().handlers.clear()


def test_configure_logging_is_idempotent(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "log_dir", str(tmp_path))
    logmod.configure_logging()
    handlers_after_first = list(stdlib_logging.getLogger().handlers)

    logmod.configure_logging()  # second call must be a no-op

    assert stdlib_logging.getLogger().handlers == handlers_after_first


def test_configure_logging_attaches_console_and_file_handlers(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "log_dir", str(tmp_path))
    monkeypatch.setattr(settings, "log_to_file", True)

    logmod.configure_logging()

    root = stdlib_logging.getLogger()
    # 1 stderr stream handler + 2 rotating file handlers (cdf.log, cdf.errors.log)
    assert len(root.handlers) == 3
    file_handlers = [h for h in root.handlers if isinstance(h, stdlib_logging.FileHandler)]
    assert len(file_handlers) == 2
    assert (tmp_path / "cdf.log").exists() or any(
        "cdf.log" in getattr(h, "baseFilename", "") for h in file_handlers
    )


def test_configure_logging_skips_file_handlers_when_disabled(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "log_dir", str(tmp_path))
    monkeypatch.setattr(settings, "log_to_file", False)

    logmod.configure_logging()

    root = stdlib_logging.getLogger()
    assert len(root.handlers) == 1
    assert not any(isinstance(h, stdlib_logging.FileHandler) for h in root.handlers)


def test_scrub_pii_redacts_sensitive_keys() -> None:
    event = {
        "email": "a@b.com",
        "api_key": "secret",
        "cookie": "abc",
        "authorization": "Bearer x",
        "safe": "keep",
    }
    out = logmod._scrub_pii(None, "info", dict(event))
    assert out["email"] == "***"
    assert out["api_key"] == "***"
    assert out["cookie"] == "***"
    assert out["authorization"] == "***"
    assert out["safe"] == "keep"


def test_bind_run_tags_subsequent_events() -> None:
    with capture_logs(processors=[merge_contextvars]) as captured:
        logmod.bind_run("abc123")
        logmod.get_logger().info("test.event", foo="bar")
        logmod.clear_run()

    assert any(e.get("run_id") == "abc123" and e.get("event") == "test.event" for e in captured)


def test_clear_run_removes_the_binding() -> None:
    with capture_logs(processors=[merge_contextvars]) as captured:
        logmod.bind_run("abc123")
        logmod.clear_run()
        logmod.get_logger().info("after.clear")

    entry = next(e for e in captured if e.get("event") == "after.clear")
    assert "run_id" not in entry


def test_file_handler_writes_json_lines(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "log_dir", str(tmp_path))
    monkeypatch.setattr(settings, "log_to_file", True)

    logmod.configure_logging()
    logmod.get_logger("test").info("file.write.test", key="value")
    for handler in stdlib_logging.getLogger().handlers:
        handler.flush()

    log_file = tmp_path / "cdf.log"
    assert log_file.exists()
    lines = [line for line in log_file.read_text().strip().splitlines() if line]
    assert lines
    entry = json.loads(lines[-1])
    assert entry["event"] == "file.write.test"
    assert entry["key"] == "value"
