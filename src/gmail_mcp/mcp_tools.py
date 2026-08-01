"""MCP tool registration for Gmail operations."""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from gmail_mcp.logging_utils import timed_tool
from gmail_mcp.service import GmailService


def create_mcp(service: GmailService) -> MCPServer:
    """
    Create and configure the Gmail MCP server.

    Args:
        service (GmailService): Gmail business service.

    Returns:
        MCPServer: Configured MCP server.
    """
    mcp = MCPServer("gmail-mcp")

    @mcp.tool()
    def gmail_accounts_list() -> dict[str, Any]:
        """
        List configured Gmail accounts and token health.

        Returns:
            dict[str, Any]: Account list response.
        """
        return timed_tool("gmail_accounts_list", None, service.accounts_list)

    @mcp.tool()
    def gmail_search(
        query: str = "",
        account_alias: str | None = None,
        label_ids: list[str] | None = None,
        page_token: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        """
        Search Gmail messages in one account or all accounts.

        Args:
            query (str): Gmail query syntax.
            account_alias (str | None): Account alias, or None to search all accounts.
            label_ids (list[str] | None): Optional Gmail label IDs.
            page_token (str | None): Page token for a single account search.
            max_results (int): Maximum results per account.

        Returns:
            dict[str, Any]: Search results grouped by account.
        """
        return timed_tool(
            "gmail_search",
            account_alias,
            lambda: service.search(account_alias, query, label_ids, page_token, max_results),
        )

    @mcp.tool()
    def gmail_get_message(account_alias: str, message_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch a Gmail message by ID.

        Args:
            account_alias (str): Account alias.
            message_id (str): Gmail message ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Normalized Gmail message.
        """
        return timed_tool(
            "gmail_get_message",
            account_alias,
            lambda: service.get_message(account_alias, message_id, include_body),
        )

    @mcp.tool()
    def gmail_get_thread(account_alias: str, thread_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch a Gmail thread by ID.

        Args:
            account_alias (str): Account alias.
            thread_id (str): Gmail thread ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Normalized Gmail thread.
        """
        return timed_tool(
            "gmail_get_thread",
            account_alias,
            lambda: service.get_thread(account_alias, thread_id, include_body),
        )

    @mcp.tool()
    def gmail_create_draft(
        account_alias: str,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Create a Gmail draft immediately.

        Args:
            account_alias (str): Account alias.
            to (list[str]): Recipient addresses.
            subject (str): Email subject.
            body (str): Email body.
            cc (list[str] | None): CC recipients.
            bcc (list[str] | None): BCC recipients.
            thread_id (str | None): Optional Gmail thread ID.

        Returns:
            dict[str, Any]: Draft creation response.
        """
        return timed_tool(
            "gmail_create_draft",
            account_alias,
            lambda: service.create_draft(account_alias, to, subject, body, cc, bcc, thread_id),
        )

    @mcp.tool()
    def gmail_send_draft(account_alias: str, draft_id: str) -> dict[str, Any]:
        """
        Prepare a pending action to send an existing Gmail draft.

        Args:
            account_alias (str): Account alias.
            draft_id (str): Gmail draft ID.

        Returns:
            dict[str, Any]: Pending confirmation response.
        """
        return timed_tool(
            "gmail_send_draft",
            account_alias,
            lambda: service.prepare_send_draft(account_alias, draft_id),
        )

    @mcp.tool()
    def gmail_send_message(
        account_alias: str,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Prepare a pending action to send a Gmail message.

        Args:
            account_alias (str): Account alias.
            to (list[str]): Recipient addresses.
            subject (str): Email subject.
            body (str): Email body.
            cc (list[str] | None): CC recipients.
            bcc (list[str] | None): BCC recipients.
            thread_id (str | None): Optional Gmail thread ID.

        Returns:
            dict[str, Any]: Pending confirmation response.
        """
        return timed_tool(
            "gmail_send_message",
            account_alias,
            lambda: service.prepare_send_message(account_alias, to, subject, body, cc, bcc, thread_id),
        )

    @mcp.tool()
    def gmail_modify_labels(
        account_alias: str,
        message_id: str,
        add_label_ids: list[str] | None = None,
        remove_label_ids: list[str] | None = None,
        trash: bool = False,
    ) -> dict[str, Any]:
        """
        Prepare a pending action to modify Gmail labels or move a message to trash.

        Args:
            account_alias (str): Account alias.
            message_id (str): Gmail message ID.
            add_label_ids (list[str] | None): Label IDs to add.
            remove_label_ids (list[str] | None): Label IDs to remove.
            trash (bool): Whether to move the message to trash.

        Returns:
            dict[str, Any]: Pending confirmation response.
        """
        return timed_tool(
            "gmail_modify_labels",
            account_alias,
            lambda: service.prepare_modify_labels(account_alias, message_id, add_label_ids, remove_label_ids, trash),
        )

    @mcp.tool()
    def gmail_pending_action_confirm(pending_action_id: str) -> dict[str, Any]:
        """
        Execute a pending Gmail write action.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            dict[str, Any]: Completed action response.
        """
        return timed_tool(
            "gmail_pending_action_confirm",
            None,
            lambda: service.confirm_pending_action(pending_action_id),
        )

    @mcp.tool()
    def gmail_pending_action_cancel(pending_action_id: str) -> dict[str, Any]:
        """
        Cancel a pending Gmail write action.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            dict[str, Any]: Cancelled action response.
        """
        return timed_tool(
            "gmail_pending_action_cancel",
            None,
            lambda: service.cancel_pending_action(pending_action_id),
        )

    return mcp
