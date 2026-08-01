"""Configuration loading for the Gmail MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_SCOPES = (
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
)


@dataclass(frozen=True)
class Config:
    """
    Runtime settings for the Gmail MCP server.

    Args:
        host (str): Interface uvicorn should bind to.
        port (int): Port uvicorn should bind to.
        database_url (str): SQLAlchemy database URL.
        google_client_id (str): Google OAuth client ID.
        google_client_secret (str): Google OAuth client secret.
        google_redirect_uri (str): OAuth callback URL registered in Google Cloud.
        encryption_key (str): Fernet key or passphrase used to encrypt refresh tokens.
        admin_token (str): Bearer/query token used for admin routes.
        mcp_bearer_token (str): Bearer token required for MCP requests.
        allowed_hosts (tuple[str, ...]): Host headers accepted by the MCP transport.
        allowed_origins (tuple[str, ...]): Browser origins accepted by the MCP transport.
        oauth_scopes (tuple[str, ...]): Gmail OAuth scopes requested during account onboarding.
        log_level (str): Logging level name.
    """

    host: str
    port: int
    database_url: str
    google_client_id: str
    google_client_secret: str
    google_redirect_uri: str
    encryption_key: str
    admin_token: str
    mcp_bearer_token: str
    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    oauth_scopes: tuple[str, ...]
    log_level: str


def parse_csv(value: str) -> tuple[str, ...]:
    """
    Parse a comma-separated environment value.

    Args:
        value (str): Raw comma-separated value.

    Returns:
        tuple[str, ...]: Trimmed non-empty entries.
    """
    return tuple(item.strip() for item in value.split(",") if item.strip())


def require_env(name: str) -> str:
    """
    Read a required environment variable.

    Args:
        name (str): Environment variable name.

    Returns:
        str: Environment variable value.

    Raises:
        RuntimeError: Raised when the environment variable is missing.
    """
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def load_config() -> Config:
    """
    Load server configuration from environment variables.

    Returns:
        Config: Parsed runtime configuration.
    """
    scopes = parse_csv(os.getenv("GOOGLE_OAUTH_SCOPES", ",".join(DEFAULT_SCOPES)))
    allowed_hosts = parse_csv(
        os.getenv("MCP_ALLOWED_HOSTS", "localhost,localhost:*,127.0.0.1,127.0.0.1:*")
    )
    allowed_origins = parse_csv(os.getenv("MCP_ALLOWED_ORIGINS", ""))

    return Config(
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8080")),
        database_url=os.getenv("DATABASE_URL", "sqlite:////data/gmail_mcp.sqlite3"),
        google_client_id=require_env("GOOGLE_CLIENT_ID"),
        google_client_secret=require_env("GOOGLE_CLIENT_SECRET"),
        google_redirect_uri=require_env("GOOGLE_REDIRECT_URI"),
        encryption_key=require_env("GMAIL_MCP_ENCRYPTION_KEY"),
        admin_token=require_env("ADMIN_TOKEN"),
        mcp_bearer_token=require_env("MCP_BEARER_TOKEN"),
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        oauth_scopes=scopes,
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )
