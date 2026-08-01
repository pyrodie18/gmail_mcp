"""Tests for config, security, and storage helpers."""

from __future__ import annotations

import pytest

from gmail_mcp.config import load_config, parse_csv, require_env
from gmail_mcp.security import TokenCipher, extract_bearer_token


def test_parse_csv_trims_empty_entries() -> None:
    """
    Verify comma-separated environment parsing.

    Returns:
        None: Assertions validate behavior.
    """
    assert parse_csv(" one, two ,,three ") == ("one", "two", "three")


def test_require_env_reports_missing_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Verify missing required environment values fail clearly.

    Args:
        monkeypatch (pytest.MonkeyPatch): Pytest monkeypatch fixture.

    Returns:
        None: Assertions validate behavior.
    """
    monkeypatch.delenv("MISSING_VALUE", raising=False)
    with pytest.raises(RuntimeError, match="MISSING_VALUE"):
        require_env("MISSING_VALUE")


def test_load_config_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Verify runtime config loads from environment variables.

    Args:
        monkeypatch (pytest.MonkeyPatch): Pytest monkeypatch fixture.

    Returns:
        None: Assertions validate behavior.
    """
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost/callback")
    monkeypatch.setenv("GMAIL_MCP_ENCRYPTION_KEY", "passphrase")
    monkeypatch.setenv("ADMIN_TOKEN", "admin")
    monkeypatch.setenv("MCP_BEARER_TOKEN", "mcp")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "example.com,example.com:*")
    config = load_config()
    assert config.google_client_id == "id"
    assert config.allowed_hosts == ("example.com", "example.com:*")


def test_token_cipher_round_trip() -> None:
    """
    Verify token encryption and decryption.

    Returns:
        None: Assertions validate behavior.
    """
    cipher = TokenCipher("a strong local passphrase")
    encrypted = cipher.encrypt("refresh-token")
    assert encrypted != "refresh-token"
    assert cipher.decrypt(encrypted) == "refresh-token"


def test_extract_bearer_token() -> None:
    """
    Verify bearer token parsing.

    Returns:
        None: Assertions validate behavior.
    """
    assert extract_bearer_token({"Authorization": "Bearer token-value"}) == "token-value"
    assert extract_bearer_token({"Authorization": "Basic token-value"}) is None


def test_store_account_tokens_are_not_listed(store) -> None:
    """
    Verify account listing excludes encrypted refresh tokens.

    Args:
        store: Initialized store fixture.

    Returns:
        None: Assertions validate behavior.
    """
    store.upsert_account("personal", "me@example.com", ("scope-a",), "refresh-token")
    accounts = store.list_accounts()
    assert accounts == [
        {
            "alias": "personal",
            "email": "me@example.com",
            "scopes": ["scope-a"],
            "token_status": "valid",
            "last_validation_at": accounts[0]["last_validation_at"],
        }
    ]
    account = store.get_account("personal")
    assert store.decrypt_refresh_token(account) == "refresh-token"
    assert "refresh" not in accounts[0]


def test_store_pending_action_lifecycle(store) -> None:
    """
    Verify pending action creation and cancellation.

    Args:
        store: Initialized store fixture.

    Returns:
        None: Assertions validate behavior.
    """
    pending = store.create_pending_action("send_draft", "personal", "Send draft", {"draft_id": "draft-1"})
    assert pending["status"] == "pending"
    store.cancel_pending_action(pending["pending_action_id"])
    assert store.get_pending_action(pending["pending_action_id"]).status == "cancelled"
