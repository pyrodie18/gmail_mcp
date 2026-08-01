"""ASGI app factory for the Gmail MCP server."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Mount

from gmail_mcp.admin import OAuthStateStore, create_admin_routes
from gmail_mcp.config import Config
from gmail_mcp.gmail_client import GmailClient
from gmail_mcp.logging_utils import configure_logging
from gmail_mcp.mcp_tools import create_mcp
from gmail_mcp.middleware import BearerAuthMiddleware
from gmail_mcp.security import TokenCipher
from gmail_mcp.service import GmailService
from gmail_mcp.storage import Store


def create_app(config: Config) -> Starlette:
    """
    Create the Starlette application.

    Args:
        config (Config): Runtime configuration.

    Returns:
        Starlette: Configured ASGI application.
    """
    configure_logging(config.log_level)
    store = Store(config.database_url, TokenCipher(config.encryption_key))
    store.initialize()
    gmail_client = GmailClient(config)
    service = GmailService(store, gmail_client)
    mcp = create_mcp(service)
    security = TransportSecuritySettings(
        allowed_hosts=list(config.allowed_hosts),
        allowed_origins=list(config.allowed_origins),
    )
    mcp_app = mcp.streamable_http_app(transport_security=security)
    routes = create_admin_routes(config, store, gmail_client, OAuthStateStore())
    routes.append(Mount("/", app=mcp_app))

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        """
        Run the MCP session manager for the mounted MCP app.

        Args:
            app (Starlette): Host Starlette app.

        Yields:
            AsyncIterator[None]: Lifespan control.
        """
        async with mcp.session_manager.run():
            yield

    middleware = [
        Middleware(BearerAuthMiddleware, bearer_token=config.mcp_bearer_token),
        Middleware(
            CORSMiddleware,
            allow_origins=list(config.allowed_origins),
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Last-Event-ID",
                "Mcp-Method",
                "Mcp-Name",
                "Mcp-Protocol-Version",
                "Mcp-Session-Id",
            ],
            expose_headers=["Mcp-Session-Id"],
        ),
    ]
    return Starlette(routes=routes, middleware=middleware, lifespan=lifespan)
