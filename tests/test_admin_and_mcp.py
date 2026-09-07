"""Tests for admin routes and MCP tools."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from urllib.parse import parse_qs, urlencode, urlsplit

from mcp import Client
from starlette.testclient import TestClient

from gmail_mcp.admin import OAuthStateStore, create_admin_routes, oauth_authorization_response
from gmail_mcp.app import create_app
from gmail_mcp.mcp_tools import create_mcp


class StubOAuthClient:
    """Stub OAuth client for admin route tests."""

    def authorization_url(self, alias: str, state: str, code_verifier: str) -> str:
        """
        Return a fake OAuth authorization URL.

        Args:
            alias (str): Account alias.
            state (str): OAuth state value.
            code_verifier (str): PKCE verifier for the authorization.

        Returns:
            str: Fake authorization URL.
        """
        return f"https://accounts.example.test/oauth?alias={alias}&state={state}"


class StubMcpService:
    """Stub service for MCP tool tests."""

    def accounts_list(self) -> dict:
        """
        Return fake account list.

        Returns:
            dict: Account list response.
        """
        return {"accounts": [{"alias": "personal"}]}

    def search(self, account_alias, query, label_ids, page_token, max_results) -> dict:
        """
        Return fake search results.

        Args:
            account_alias: Account alias.
            query: Gmail query.
            label_ids: Label IDs.
            page_token: Page token.
            max_results: Maximum results.

        Returns:
            dict: Search response.
        """
        return {"results": [{"account_alias": account_alias, "messages": []}]}

    def get_message(self, account_alias, message_id, include_body) -> dict:
        """
        Return fake message.

        Args:
            account_alias: Account alias.
            message_id: Message ID.
            include_body: Body inclusion flag.

        Returns:
            dict: Message response.
        """
        return {"account_alias": account_alias, "message": {"id": message_id, "body": include_body}}

    def get_thread(self, account_alias, thread_id, include_body) -> dict:
        """
        Return fake thread.

        Args:
            account_alias: Account alias.
            thread_id: Thread ID.
            include_body: Body inclusion flag.

        Returns:
            dict: Thread response.
        """
        return {"account_alias": account_alias, "thread": {"id": thread_id, "body": include_body}}

    def create_draft(self, account_alias, to, subject, body, cc, bcc, thread_id) -> dict:
        """
        Return fake draft.

        Args:
            account_alias: Account alias.
            to: Recipients.
            subject: Subject.
            body: Body.
            cc: CC recipients.
            bcc: BCC recipients.
            thread_id: Thread ID.

        Returns:
            dict: Draft response.
        """
        return {"account_alias": account_alias, "draft": {"id": "draft-1"}}

    def prepare_send_draft(self, account_alias, draft_id) -> dict:
        """
        Return fake pending draft-send action.

        Args:
            account_alias: Account alias.
            draft_id: Draft ID.

        Returns:
            dict: Pending action response.
        """
        return {"pending_action": {"pending_action_id": draft_id}, "confirmation_required": True}

    def prepare_send_message(self, account_alias, to, subject, body, cc, bcc, thread_id) -> dict:
        """
        Return fake pending send action.

        Args:
            account_alias: Account alias.
            to: Recipients.
            subject: Subject.
            body: Body.
            cc: CC recipients.
            bcc: BCC recipients.
            thread_id: Thread ID.

        Returns:
            dict: Pending action response.
        """
        return {"pending_action": {"pending_action_id": "send-1"}, "confirmation_required": True}

    def prepare_modify_labels(self, account_alias, message_id, add_label_ids, remove_label_ids, trash) -> dict:
        """
        Return fake pending label action.

        Args:
            account_alias: Account alias.
            message_id: Message ID.
            add_label_ids: Labels to add.
            remove_label_ids: Labels to remove.
            trash: Trash flag.

        Returns:
            dict: Pending action response.
        """
        return {"pending_action": {"pending_action_id": message_id}, "confirmation_required": True}

    def confirm_pending_action(self, pending_action_id) -> dict:
        """
        Return fake confirmation result.

        Args:
            pending_action_id: Pending action ID.

        Returns:
            dict: Confirmation response.
        """
        return {"pending_action_id": pending_action_id, "status": "completed"}

    def cancel_pending_action(self, pending_action_id) -> dict:
        """
        Return fake cancellation result.

        Args:
            pending_action_id: Pending action ID.

        Returns:
            dict: Cancellation response.
        """
        return {"pending_action_id": pending_action_id, "status": "cancelled"}


def test_admin_accounts_requires_token(config, store) -> None:
    """
    Verify admin routes require authorization.

    Args:
        config: Test configuration.
        store: Initialized store fixture.

    Returns:
        None: Assertions validate behavior.
    """
    app = create_app(config)
    with TestClient(app) as client:
        response = client.get("/admin/accounts")
        assert response.status_code == 401
        response = client.get("/admin/accounts", headers={"Authorization": "Bearer admin-token"})
        assert response.status_code == 200


def test_mcp_route_requires_bearer_token(config) -> None:
    """
    Verify MCP routes require bearer authentication.

    Args:
        config: Test configuration.

    Returns:
        None: Assertions validate behavior.
    """
    app = create_app(config)
    with TestClient(app) as client:
        response = client.post("/mcp", json={})
        assert response.status_code == 401


def test_admin_oauth_start_redirects(config, store) -> None:
    """
    Verify admin OAuth start redirects to Google authorization.

    Args:
        config: Test configuration.
        store: Initialized store fixture.

    Returns:
        None: Assertions validate behavior.
    """
    routes = create_admin_routes(config, store, StubOAuthClient(), OAuthStateStore())
    from starlette.applications import Starlette

    app = Starlette(routes=routes)
    with TestClient(app, follow_redirects=False) as client:
        response = client.get("/admin/oauth/start?alias=personal&token=admin-token")
        assert response.status_code == 307
        assert response.headers["location"].startswith("https://accounts.example.test/oauth?alias=personal")


def test_oauth_state_store_preserves_pkce_verifier() -> None:
    """Verify a PKCE verifier is retained for one OAuth callback only."""
    states = OAuthStateStore()
    state = states.create("personal", "pkce-verifier")

    oauth_state = states.pop(state)

    assert oauth_state is not None
    assert oauth_state.alias == "personal"
    assert oauth_state.code_verifier == "pkce-verifier"
    assert states.pop(state) is None


def test_admin_oauth_callback_uses_configured_redirect_uri(config) -> None:
    """Verify callback token exchange retains HTTPS behind a reverse proxy."""
    config = replace(config, google_redirect_uri="https://gmail-mcp.example.com/admin/oauth/callback")
    state = json.dumps({"alias": "personal", "state": "csrf-token"})
    callback_url = urlsplit(
        oauth_authorization_response(
            config,
            urlencode(
                {
                    "state": state,
                    "code": "authorization-code",
                    "scope": "https://www.googleapis.com/auth/gmail.modify",
                }
            ),
        )
    )
    assert (callback_url.scheme, callback_url.netloc, callback_url.path) == (
        "https",
        "gmail-mcp.example.com",
        "/admin/oauth/callback",
    )
    assert parse_qs(callback_url.query) == {
        "code": ["authorization-code"],
        "scope": ["https://www.googleapis.com/auth/gmail.modify"],
        "state": [state],
    }


def test_mcp_lists_expected_tools() -> None:
    """
    Verify MCP exposes the planned tool surface.

    Returns:
        None: Assertions validate behavior.
    """
    async def run_check() -> None:
        """
        Run the asynchronous MCP client check.

        Returns:
            None: Assertions validate behavior.
        """
        mcp = create_mcp(StubMcpService())
        async with Client(mcp) as client:
            tools = await client.list_tools()
            names = {tool.name for tool in tools.tools}
            assert {
                "gmail_accounts_list",
                "gmail_search",
                "gmail_get_message",
                "gmail_get_thread",
                "gmail_create_draft",
                "gmail_send_draft",
                "gmail_send_message",
                "gmail_modify_labels",
                "gmail_pending_action_confirm",
                "gmail_pending_action_cancel",
            } <= names

    asyncio.run(run_check())


def test_mcp_tool_call_returns_structured_content() -> None:
    """
    Verify MCP tool calls return structured content.

    Returns:
        None: Assertions validate behavior.
    """
    async def run_check() -> None:
        """
        Run the asynchronous MCP tool call.

        Returns:
            None: Assertions validate behavior.
        """
        mcp = create_mcp(StubMcpService())
        async with Client(mcp) as client:
            result = await client.call_tool("gmail_accounts_list", {})
            assert result.structured_content == {"accounts": [{"alias": "personal"}]}
            assert result.is_error is False

    asyncio.run(run_check())
