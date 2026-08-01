"""Shared test fixtures for Gmail MCP."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from cryptography.fernet import Fernet

from gmail_mcp.config import Config
from gmail_mcp.security import TokenCipher
from gmail_mcp.storage import Store


@pytest.fixture
def config(tmp_path) -> Config:
    """
    Build a test configuration.

    Args:
        tmp_path: Pytest temporary path fixture.

    Returns:
        Config: Test configuration.
    """
    return Config(
        host="127.0.0.1",
        port=8080,
        database_url=f"sqlite:///{tmp_path / 'gmail_mcp.sqlite3'}",
        google_client_id="client-id",
        google_client_secret="client-secret",
        google_redirect_uri="http://testserver/admin/oauth/callback",
        encryption_key=Fernet.generate_key().decode("utf-8"),
        admin_token="admin-token",
        mcp_bearer_token="mcp-token",
        allowed_hosts=("testserver", "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"),
        allowed_origins=(),
        oauth_scopes=("https://www.googleapis.com/auth/gmail.modify",),
        log_level="INFO",
    )


@pytest.fixture
def store(config: Config) -> Iterator[Store]:
    """
    Build an initialized test store.

    Args:
        config (Config): Test configuration.

    Yields:
        Iterator[Store]: Initialized store.
    """
    test_store = Store(config.database_url, TokenCipher(config.encryption_key))
    test_store.initialize()
    yield test_store
