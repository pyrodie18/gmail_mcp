"""Admin HTTP routes for account onboarding and management."""

from __future__ import annotations

import json
import secrets
from urllib.parse import urlencode

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from gmail_mcp.config import Config
from gmail_mcp.gmail_client import GmailClient
from gmail_mcp.security import constant_time_equals, extract_bearer_token
from gmail_mcp.storage import Store


class OAuthState:
    """Single-use state retained while a Google OAuth authorization is pending."""

    def __init__(self, alias: str, code_verifier: str) -> None:
        """Store the account alias and PKCE verifier for an authorization."""
        self.alias = alias
        self.code_verifier = code_verifier


class OAuthStateStore:
    """In-memory OAuth state tracker for admin account onboarding."""

    def __init__(self) -> None:
        """
        Create an OAuth state store.

        Returns:
            None: The store starts empty.
        """
        self._states: dict[str, OAuthState] = {}

    def create(self, alias: str, code_verifier: str) -> str:
        """
        Create an OAuth state for an alias.

        Args:
            alias (str): Account alias.
            code_verifier (str): PKCE verifier for the authorization.

        Returns:
            str: New state token.
        """
        state = secrets.token_urlsafe(24)
        self._states[state] = OAuthState(alias, code_verifier)
        return state

    def pop(self, state: str) -> OAuthState | None:
        """
        Resolve and remove an OAuth state.

        Args:
            state (str): OAuth state token.

        Returns:
            OAuthState | None: Matching state details when the state is valid.
        """
        return self._states.pop(state, None)


def admin_authorized(request: Request, config: Config) -> bool:
    """
    Check whether an admin request is authorized.

    Args:
        request (Request): Incoming HTTP request.
        config (Config): Runtime configuration.

    Returns:
        bool: True when the request carries the admin token.
    """
    token = request.query_params.get("token") or extract_bearer_token(request.headers)
    return bool(token and constant_time_equals(token, config.admin_token))


def require_admin(request: Request, config: Config) -> Response | None:
    """
    Build an unauthorized response when an admin request is not authorized.

    Args:
        request (Request): Incoming HTTP request.
        config (Config): Runtime configuration.

    Returns:
        Response | None: Unauthorized response or None when authorized.
    """
    if admin_authorized(request, config):
        return None
    return JSONResponse({"error": "admin authorization required"}, status_code=401)


def oauth_authorization_response(config: Config, query: str) -> str:
    """Build an OAuth callback URL using the configured public redirect URI."""
    return f"{config.google_redirect_uri}?{query}"


def create_admin_routes(config: Config, store: Store, gmail_client: GmailClient, states: OAuthStateStore) -> list:
    """
    Create Starlette route definitions for admin endpoints.

    Args:
        config (Config): Runtime configuration.
        store (Store): Persistent state store.
        gmail_client (GmailClient): Gmail API wrapper.
        states (OAuthStateStore): OAuth state tracker.

    Returns:
        list: Starlette route definitions.
    """
    from starlette.routing import Route

    async def health(request: Request) -> Response:
        """
        Return service health.

        Args:
            request (Request): Incoming request.

        Returns:
            Response: JSON health response.
        """
        return JSONResponse({"status": "ok"})

    async def list_accounts(request: Request) -> Response:
        """
        Return configured account summaries.

        Args:
            request (Request): Incoming request.

        Returns:
            Response: JSON account list.
        """
        unauthorized = require_admin(request, config)
        if unauthorized:
            return unauthorized
        return JSONResponse({"accounts": store.list_accounts()})

    async def remove_account(request: Request) -> Response:
        """
        Remove a configured account.

        Args:
            request (Request): Incoming request.

        Returns:
            Response: JSON removal result.
        """
        unauthorized = require_admin(request, config)
        if unauthorized:
            return unauthorized
        alias = request.path_params["alias"]
        return JSONResponse({"removed": store.remove_account(alias), "alias": alias})

    async def oauth_start(request: Request) -> Response:
        """
        Start Google OAuth for an account alias.

        Args:
            request (Request): Incoming request.

        Returns:
            Response: Redirect response to Google.
        """
        unauthorized = require_admin(request, config)
        if unauthorized:
            return unauthorized
        alias = (request.query_params.get("alias") or "").strip()
        if not alias:
            return JSONResponse({"error": "alias query parameter is required"}, status_code=400)
        code_verifier = secrets.token_urlsafe(64)
        state = states.create(alias, code_verifier)
        return RedirectResponse(gmail_client.authorization_url(alias, state, code_verifier))

    async def oauth_callback(request: Request) -> Response:
        """
        Complete Google OAuth and store the account token.

        Args:
            request (Request): Incoming callback request.

        Returns:
            Response: HTML completion response.
        """
        state_payload = request.query_params.get("state")
        if not state_payload:
            return JSONResponse({"error": "missing OAuth state"}, status_code=400)
        try:
            parsed_state = json.loads(state_payload)
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid OAuth state"}, status_code=400)

        oauth_state = states.pop(parsed_state.get("state", ""))
        if not oauth_state or oauth_state.alias != parsed_state.get("alias"):
            return JSONResponse({"error": "invalid or expired OAuth state"}, status_code=400)

        # The request may have arrived through a TLS-terminating reverse proxy.
        # Use the configured redirect URI as the callback origin so OAuthlib
        # receives the same HTTPS URL that was registered with Google.
        authorization_response = oauth_authorization_response(config, request.url.query)
        oauth_result = gmail_client.complete_oauth_callback(
            authorization_response, oauth_state.code_verifier
        )
        account = store.upsert_account(
            oauth_state.alias,
            oauth_result.email,
            oauth_result.scopes,
            oauth_result.refresh_token,
        )
        query = urlencode({"alias": account["alias"], "email": account["email"]})
        return HTMLResponse(f"<html><body>Gmail account connected. {query}</body></html>")

    return [
        Route("/health", health, methods=["GET"]),
        Route("/admin/accounts", list_accounts, methods=["GET"]),
        Route("/admin/accounts/{alias}", remove_account, methods=["DELETE"]),
        Route("/admin/oauth/start", oauth_start, methods=["GET"]),
        Route("/admin/oauth/callback", oauth_callback, methods=["GET"]),
    ]
