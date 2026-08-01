"""Tests for Gmail service behavior."""

from __future__ import annotations

import pytest

from gmail_mcp.service import GmailService


class FakeGmailClient:
    """Fake Gmail client for service tests."""

    def __init__(self) -> None:
        """
        Create a fake Gmail client.

        Returns:
            None: The fake starts with an empty call list.
        """
        self.calls: list[tuple] = []

    def service_for_account(self, account, refresh_token: str):
        """
        Return a fake Gmail service.

        Args:
            account: Stored account.
            refresh_token (str): Plaintext refresh token.

        Returns:
            str: Fake Gmail service ID.
        """
        self.calls.append(("service", account.alias, refresh_token))
        return f"service:{account.alias}"

    def search_messages(self, service, query, label_ids, page_token, max_results):
        """
        Return fake search results.

        Args:
            service: Fake service.
            query: Gmail query.
            label_ids: Label IDs.
            page_token: Page token.
            max_results: Maximum results.

        Returns:
            dict: Fake search result.
        """
        return {"messages": [{"id": "msg-1"}], "next_page_token": None, "result_size_estimate": 1}

    def get_message(self, service, message_id: str, include_body: bool = True):
        """
        Return a fake message.

        Args:
            service: Fake service.
            message_id (str): Message ID.
            include_body (bool): Body inclusion flag.

        Returns:
            dict: Fake message.
        """
        return {"id": message_id, "body": "body" if include_body else None}

    def get_thread(self, service, thread_id: str, include_body: bool = True):
        """
        Return a fake thread.

        Args:
            service: Fake service.
            thread_id (str): Thread ID.
            include_body (bool): Body inclusion flag.

        Returns:
            dict: Fake thread.
        """
        return {"id": thread_id, "messages": []}

    def create_draft(self, service, message: dict):
        """
        Return a fake draft response.

        Args:
            service: Fake service.
            message (dict): Draft message.

        Returns:
            dict: Fake draft.
        """
        self.calls.append(("create_draft", service, message))
        return {"id": "draft-1"}

    def send_draft(self, service, draft_id: str):
        """
        Return a fake draft-send response.

        Args:
            service: Fake service.
            draft_id (str): Draft ID.

        Returns:
            dict: Fake sent message.
        """
        self.calls.append(("send_draft", service, draft_id))
        return {"id": "sent-1"}

    def send_message(self, service, message: dict):
        """
        Return a fake send response.

        Args:
            service: Fake service.
            message (dict): Message fields.

        Returns:
            dict: Fake sent message.
        """
        self.calls.append(("send_message", service, message))
        return {"id": "sent-2"}

    def modify_labels(self, service, message_id: str, add_label_ids: list[str], remove_label_ids: list[str]):
        """
        Return a fake label modification response.

        Args:
            service: Fake service.
            message_id (str): Message ID.
            add_label_ids (list[str]): Labels to add.
            remove_label_ids (list[str]): Labels to remove.

        Returns:
            dict: Fake modified message.
        """
        self.calls.append(("modify_labels", service, message_id, add_label_ids, remove_label_ids))
        return {"id": message_id, "labelIds": add_label_ids}

    def trash_message(self, service, message_id: str):
        """
        Return a fake trash response.

        Args:
            service: Fake service.
            message_id (str): Message ID.

        Returns:
            dict: Fake trashed message.
        """
        self.calls.append(("trash_message", service, message_id))
        return {"id": message_id, "labelIds": ["TRASH"]}


@pytest.fixture
def gmail_service(store) -> GmailService:
    """
    Build a Gmail service with one account and a fake client.

    Args:
        store: Initialized store fixture.

    Returns:
        GmailService: Service under test.
    """
    store.upsert_account("personal", "me@example.com", ("scope-a",), "refresh-token")
    return GmailService(store, FakeGmailClient())


def test_search_single_account(gmail_service: GmailService) -> None:
    """
    Verify single-account search results include account metadata.

    Args:
        gmail_service (GmailService): Service under test.

    Returns:
        None: Assertions validate behavior.
    """
    result = gmail_service.search("personal", "from:a@example.com")
    assert result["results"][0]["messages"] == [{"id": "msg-1"}]
    assert result["results"][0]["account_alias"] == "personal"


def test_create_draft_executes_immediately(gmail_service: GmailService) -> None:
    """
    Verify draft creation does not require pending confirmation.

    Args:
        gmail_service (GmailService): Service under test.

    Returns:
        None: Assertions validate behavior.
    """
    result = gmail_service.create_draft("personal", ["a@example.com"], "Subject", "Body")
    assert result["draft"] == {"id": "draft-1"}


def test_send_message_requires_confirmation(gmail_service: GmailService) -> None:
    """
    Verify send-message prepares and then executes a pending action.

    Args:
        gmail_service (GmailService): Service under test.

    Returns:
        None: Assertions validate behavior.
    """
    pending = gmail_service.prepare_send_message("personal", ["a@example.com"], "Subject", "Body")
    pending_id = pending["pending_action"]["pending_action_id"]
    assert pending["confirmation_required"] is True
    result = gmail_service.confirm_pending_action(pending_id)
    assert result["status"] == "completed"
    assert result["result"] == {"id": "sent-2"}


def test_trash_cannot_be_combined_with_label_changes(gmail_service: GmailService) -> None:
    """
    Verify trash actions reject combined label changes.

    Args:
        gmail_service (GmailService): Service under test.

    Returns:
        None: Assertions validate behavior.
    """
    with pytest.raises(ValueError, match="trash cannot be combined"):
        gmail_service.prepare_modify_labels("personal", "msg-1", ["STARRED"], [], trash=True)
