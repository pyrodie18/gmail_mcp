"""Business logic for Gmail MCP tools."""

from __future__ import annotations

import json
from typing import Any

from gmail_mcp.gmail_client import GmailClient, GmailClientError
from gmail_mcp.models import Account, PendingAction
from gmail_mcp.storage import Store, sanitize_pending_action


class GmailService:
    """Coordinate storage and Gmail API operations."""

    def __init__(self, store: Store, gmail_client: GmailClient) -> None:
        """
        Create a Gmail service.

        Args:
            store (Store): Persistent state store.
            gmail_client (GmailClient): Gmail API wrapper.
        """
        self.store = store
        self.gmail_client = gmail_client

    def accounts_list(self) -> dict[str, Any]:
        """
        List configured Gmail accounts.

        Returns:
            dict[str, Any]: Account list response.
        """
        return {"accounts": self.store.list_accounts()}

    def search(
        self,
        account_alias: str | None,
        query: str = "",
        label_ids: list[str] | None = None,
        page_token: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        """
        Search one account or all configured accounts.

        Args:
            account_alias (str | None): Account alias or None for all accounts.
            query (str): Gmail query syntax.
            label_ids (list[str] | None): Optional label IDs.
            page_token (str | None): Page token for single-account searches.
            max_results (int): Maximum results per account.

        Returns:
            dict[str, Any]: Search response.
        """
        if account_alias:
            account = self.store.get_account(account_alias)
            return {"results": [self._search_account(account, query, label_ids, page_token, max_results)]}

        if page_token:
            raise ValueError("page_token can only be used when account_alias is set")
        results = []
        for account_summary in self.store.list_accounts():
            account = self.store.get_account(account_summary["alias"])
            results.append(self._search_account(account, query, label_ids, None, max_results))
        return {"results": results}

    def get_message(self, account_alias: str, message_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch a Gmail message.

        Args:
            account_alias (str): Account alias.
            message_id (str): Gmail message ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Message response.
        """
        account, service = self._service_for_alias(account_alias)
        message = self.gmail_client.get_message(service, message_id, include_body=include_body)
        return {"account_alias": account.alias, "message": message}

    def get_thread(self, account_alias: str, thread_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch a Gmail thread.

        Args:
            account_alias (str): Account alias.
            thread_id (str): Gmail thread ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Thread response.
        """
        account, service = self._service_for_alias(account_alias)
        thread = self.gmail_client.get_thread(service, thread_id, include_body=include_body)
        return {"account_alias": account.alias, "thread": thread}

    def create_draft(
        self,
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
            thread_id (str | None): Optional thread ID.

        Returns:
            dict[str, Any]: Draft creation response.
        """
        self._validate_message_fields(to, subject, body)
        account, service = self._service_for_alias(account_alias)
        draft = self.gmail_client.create_draft(
            service,
            {"to": to, "cc": cc or [], "bcc": bcc or [], "subject": subject, "body": body, "thread_id": thread_id},
        )
        return {"account_alias": account.alias, "draft": draft}

    def prepare_send_draft(self, account_alias: str, draft_id: str) -> dict[str, Any]:
        """
        Create a pending action for sending a draft.

        Args:
            account_alias (str): Account alias.
            draft_id (str): Gmail draft ID.

        Returns:
            dict[str, Any]: Pending action response.
        """
        self.store.get_account(account_alias)
        summary = f"Send Gmail draft {draft_id} from account {account_alias}"
        return self._pending_response("send_draft", account_alias, summary, {"draft_id": draft_id})

    def prepare_send_message(
        self,
        account_alias: str,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Create a pending action for sending a message.

        Args:
            account_alias (str): Account alias.
            to (list[str]): Recipient addresses.
            subject (str): Email subject.
            body (str): Email body.
            cc (list[str] | None): CC recipients.
            bcc (list[str] | None): BCC recipients.
            thread_id (str | None): Optional thread ID.

        Returns:
            dict[str, Any]: Pending action response.
        """
        self.store.get_account(account_alias)
        self._validate_message_fields(to, subject, body)
        payload = {"to": to, "cc": cc or [], "bcc": bcc or [], "subject": subject, "body": body, "thread_id": thread_id}
        summary = f"Send Gmail message from {account_alias} to {', '.join(to)} with subject {subject!r}"
        return self._pending_response("send_message", account_alias, summary, payload)

    def prepare_modify_labels(
        self,
        account_alias: str,
        message_id: str,
        add_label_ids: list[str] | None = None,
        remove_label_ids: list[str] | None = None,
        trash: bool = False,
    ) -> dict[str, Any]:
        """
        Create a pending action for changing labels or moving a message to trash.

        Args:
            account_alias (str): Account alias.
            message_id (str): Gmail message ID.
            add_label_ids (list[str] | None): Label IDs to add.
            remove_label_ids (list[str] | None): Label IDs to remove.
            trash (bool): Whether to move the message to trash.

        Returns:
            dict[str, Any]: Pending action response.
        """
        self.store.get_account(account_alias)
        add_label_ids = add_label_ids or []
        remove_label_ids = remove_label_ids or []
        if trash and (add_label_ids or remove_label_ids):
            raise ValueError("trash cannot be combined with label modifications")
        if not trash and not add_label_ids and not remove_label_ids:
            raise ValueError("At least one label change or trash=true is required")

        action_type = "trash_message" if trash else "modify_labels"
        summary = self._label_summary(account_alias, message_id, add_label_ids, remove_label_ids, trash)
        payload = {"message_id": message_id, "add_label_ids": add_label_ids, "remove_label_ids": remove_label_ids}
        return self._pending_response(action_type, account_alias, summary, payload)

    def confirm_pending_action(self, pending_action_id: str) -> dict[str, Any]:
        """
        Execute a pending write action.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            dict[str, Any]: Execution response.
        """
        pending = self.store.get_pending_action(pending_action_id)
        if pending.status != "pending":
            raise ValueError(f"Pending action is already {pending.status}")
        payload = json.loads(pending.payload_json)
        account, service = self._service_for_alias(pending.account_alias)

        if pending.action_type == "send_draft":
            result = self.gmail_client.send_draft(service, payload["draft_id"])
        elif pending.action_type == "send_message":
            result = self.gmail_client.send_message(service, payload)
        elif pending.action_type == "modify_labels":
            result = self.gmail_client.modify_labels(
                service,
                payload["message_id"],
                payload.get("add_label_ids", []),
                payload.get("remove_label_ids", []),
            )
        elif pending.action_type == "trash_message":
            result = self.gmail_client.trash_message(service, payload["message_id"])
        else:
            raise ValueError(f"Unsupported pending action type: {pending.action_type}")

        self.store.complete_pending_action(pending_action_id)
        return {
            "account_alias": account.alias,
            "pending_action_id": pending_action_id,
            "status": "completed",
            "result": result,
        }

    def cancel_pending_action(self, pending_action_id: str) -> dict[str, Any]:
        """
        Cancel a pending write action.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            dict[str, Any]: Cancelled action response.
        """
        pending = self.store.get_pending_action(pending_action_id)
        if pending.status != "pending":
            raise ValueError(f"Pending action is already {pending.status}")
        self.store.cancel_pending_action(pending_action_id)
        return {"pending_action_id": pending_action_id, "status": "cancelled"}

    def _service_for_alias(self, account_alias: str) -> tuple[Account, Any]:
        """
        Build a Gmail service for an account alias.

        Args:
            account_alias (str): Account alias.

        Returns:
            tuple[Account, Any]: Account model and Gmail service.
        """
        account = self.store.get_account(account_alias)
        refresh_token = self.store.decrypt_refresh_token(account)
        try:
            service = self.gmail_client.service_for_account(account, refresh_token)
        except GmailClientError:
            self.store.update_token_status(account.alias, "invalid")
            raise
        self.store.update_token_status(account.alias, "valid")
        return account, service

    def _search_account(
        self,
        account: Account,
        query: str,
        label_ids: list[str] | None,
        page_token: str | None,
        max_results: int,
    ) -> dict[str, Any]:
        """
        Search a single account.

        Args:
            account (Account): Account to search.
            query (str): Gmail query string.
            label_ids (list[str] | None): Optional label IDs.
            page_token (str | None): Optional page token.
            max_results (int): Maximum results.

        Returns:
            dict[str, Any]: Account-specific search result.
        """
        refresh_token = self.store.decrypt_refresh_token(account)
        service = self.gmail_client.service_for_account(account, refresh_token)
        result = self.gmail_client.search_messages(service, query, label_ids, page_token, max_results)
        result["account_alias"] = account.alias
        result["email"] = account.email
        return result

    def _pending_response(
        self,
        action_type: str,
        account_alias: str,
        summary: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Create a standardized pending-action response.

        Args:
            action_type (str): Pending action type.
            account_alias (str): Account alias.
            summary (str): Safe action summary.
            payload (dict[str, Any]): Action payload.

        Returns:
            dict[str, Any]: Pending action response.
        """
        pending = self.store.create_pending_action(action_type, account_alias, summary, payload)
        return {
            "status": "pending_confirmation",
            "pending_action": pending,
            "confirmation_required": True,
            "confirmation_tool": "gmail_pending_action_confirm",
        }

    @staticmethod
    def _validate_message_fields(to: list[str], subject: str, body: str) -> None:
        """
        Validate required email message fields.

        Args:
            to (list[str]): Recipient addresses.
            subject (str): Email subject.
            body (str): Email body.

        Returns:
            None: Validation succeeds or raises.
        """
        if not to:
            raise ValueError("At least one recipient is required")
        if not subject.strip():
            raise ValueError("subject is required")
        if not body.strip():
            raise ValueError("body is required")

    @staticmethod
    def _label_summary(
        account_alias: str,
        message_id: str,
        add_label_ids: list[str],
        remove_label_ids: list[str],
        trash: bool,
    ) -> str:
        """
        Build a safe label modification summary.

        Args:
            account_alias (str): Account alias.
            message_id (str): Gmail message ID.
            add_label_ids (list[str]): Labels to add.
            remove_label_ids (list[str]): Labels to remove.
            trash (bool): Whether the action moves the message to trash.

        Returns:
            str: Safe action summary.
        """
        if trash:
            return f"Move Gmail message {message_id} from account {account_alias} to trash"
        return (
            f"Modify labels on Gmail message {message_id} from account {account_alias}; "
            f"add={add_label_ids}; remove={remove_label_ids}"
        )


def pending_action_to_dict(pending: PendingAction) -> dict[str, Any]:
    """
    Convert a pending action into a safe dictionary.

    Args:
        pending (PendingAction): Pending action model.

    Returns:
        dict[str, Any]: Safe pending action fields.
    """
    return sanitize_pending_action(pending)
