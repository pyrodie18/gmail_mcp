"""Tests for Gmail client helpers."""

from __future__ import annotations

import base64
from email import message_from_bytes

from gmail_mcp.gmail_client import build_raw_message, normalize_message


def test_build_raw_message_sets_headers() -> None:
    """
    Verify raw Gmail messages include expected headers and body.

    Returns:
        None: Assertions validate behavior.
    """
    raw = build_raw_message({"to": ["a@example.com"], "subject": "Subject", "body": "Body", "cc": [], "bcc": []})
    decoded = base64.urlsafe_b64decode(raw.encode("utf-8"))
    message = message_from_bytes(decoded)
    assert message["To"] == "a@example.com"
    assert message["Subject"] == "Subject"


def test_normalize_message_extracts_body_and_attachments() -> None:
    """
    Verify Gmail message normalization extracts safe content.

    Returns:
        None: Assertions validate behavior.
    """
    body = base64.urlsafe_b64encode("hello".encode("utf-8")).decode("utf-8").rstrip("=")
    message = {
        "id": "msg-1",
        "threadId": "thread-1",
        "labelIds": ["INBOX"],
        "payload": {
            "headers": [{"name": "Subject", "value": "Hi"}, {"name": "X-Secret", "value": "No"}],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": body}},
                {
                    "filename": "file.txt",
                    "mimeType": "text/plain",
                    "body": {"attachmentId": "att-1", "size": 12},
                },
            ],
        },
    }
    normalized = normalize_message(message)
    assert normalized["headers"] == {"Subject": "Hi"}
    assert normalized["body"] == "hello"
    assert normalized["attachments"] == [
        {"filename": "file.txt", "mime_type": "text/plain", "attachment_id": "att-1", "size": 12}
    ]
