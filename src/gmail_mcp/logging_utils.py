"""Logging helpers for structured Gmail MCP events."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


def configure_logging(level: str) -> None:
    """
    Configure process logging.

    Args:
        level (str): Logging level name.

    Returns:
        None: Logging is configured globally.
    """
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(message)s")


def log_event(event: str, **fields: Any) -> None:
    """
    Write a structured JSON log event.

    Args:
        event (str): Event name.
        **fields (Any): Additional sanitized fields.

    Returns:
        None: The event is written to the root logger.
    """
    payload = {"event": event, **fields}
    logging.info(json.dumps(payload, sort_keys=True, default=str))


def timed_tool(tool_name: str, account_alias: str | None, callback: Callable[[], T]) -> T:
    """
    Execute a tool callback and log sanitized outcome metadata.

    Args:
        tool_name (str): MCP tool name.
        account_alias (str | None): Gmail account alias when applicable.
        callback (Callable[[], T]): Callback to execute.

    Returns:
        T: Callback result.
    """
    start_time = time.perf_counter()
    try:
        result = callback()
    except Exception as exc:
        log_event(
            "tool_call_failed",
            tool=tool_name,
            account_alias=account_alias,
            latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
            error_code=getattr(exc, "error_code", exc.__class__.__name__),
        )
        raise
    log_event(
        "tool_call_succeeded",
        tool=tool_name,
        account_alias=account_alias,
        latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
    )
    return result
