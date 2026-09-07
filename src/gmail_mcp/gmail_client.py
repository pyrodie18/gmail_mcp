"""Gmail API wrapper used by MCP tools and admin OAuth."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from gmail_mcp.config import Config
from gmail_mcp.models import Account


class GmailClientError(RuntimeError):
    """Error raised for sanitized Gmail API failures."""

    def __init__(self, message: str, error_code: str = "gmail_error") -> None:
        """
        Create a Gmail client error.

        Args:
            message (str): Safe error message.
            error_code (str): Machine-readable error code.
        """
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class OAuthResult:
    """
    Result of completing a Google OAuth callback.

    Args:
        email (str): Authenticated Gmail address.
        refresh_token (str): OAuth refresh token.
        scopes (tuple[str, ...]): Granted OAuth scopes.
    """

    email: str
    refresh_token: str
    scopes: tuple[str, ...]


class GmailClient:
    """Create Gmail API services and normalize Gmail responses."""

    def __init__(self, config: Config) -> None:
        """
        Create a Gmail API client.

        Args:
            config (Config): Runtime configuration.
        """
        self.config = config

    def authorization_url(self, alias: str, state: str, code_verifier: str) -> str:
        """
        Build the Google OAuth authorization URL for an account alias.

        Args:
            alias (str): Account alias being onboarded.
            state (str): CSRF state value.
            code_verifier (str): PKCE verifier for the authorization.

        Returns:
            str: Google authorization URL.
        """
        flow = self._flow(code_verifier)
        authorization_url, _ = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
            state=json.dumps({"alias": alias, "state": state}),
        )
        return authorization_url

    def complete_oauth_callback(self, authorization_response: str, code_verifier: str) -> OAuthResult:
        """
        Exchange an OAuth callback for account credentials.

        Args:
            authorization_response (str): Full callback URL received by the admin route.
            code_verifier (str): PKCE verifier from the matching authorization.

        Returns:
            OAuthResult: Authenticated account details.

        Raises:
            GmailClientError: Raised when Google does not return a refresh token.
        """
        flow = self._flow(code_verifier)
        flow.fetch_token(authorization_response=authorization_response)
        credentials = flow.credentials
        if not credentials.refresh_token:
            raise GmailClientError("Google did not return a refresh token", "missing_refresh_token")

        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        profile = execute_request(service.users().getProfile(userId="me"))
        return OAuthResult(
            email=profile["emailAddress"],
            refresh_token=credentials.refresh_token,
            scopes=tuple(credentials.scopes or self.config.oauth_scopes),
        )

    def service_for_account(self, account: Account, refresh_token: str) -> Any:
        """
        Build an authenticated Gmail service for an account.

        Args:
            account (Account): Stored account.
            refresh_token (str): Plaintext refresh token.

        Returns:
            Any: Google API Gmail service object.
        """
        credentials = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=self.config.google_client_id,
            client_secret=self.config.google_client_secret,
            scopes=account.scopes.split(),
        )
        try:
            credentials.refresh(GoogleAuthRequest())
        except RefreshError as exc:
            raise GmailClientError("Gmail token refresh failed", "token_refresh_failed") from exc
        return build("gmail", "v1", credentials=credentials, cache_discovery=False)

    def search_messages(
        self,
        service: Any,
        query: str,
        label_ids: list[str] | None = None,
        page_token: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        """
        Search Gmail messages.

        Args:
            service (Any): Authenticated Gmail service.
            query (str): Gmail query string.
            label_ids (list[str] | None): Optional Gmail label IDs.
            page_token (str | None): Optional Gmail page token.
            max_results (int): Maximum results to return.

        Returns:
            dict[str, Any]: Search result with messages and pagination token.
        """
        request = service.users().messages().list(
            userId="me",
            q=query or None,
            labelIds=label_ids,
            pageToken=page_token,
            maxResults=max(1, min(max_results, 50)),
        )
        response = execute_request(request)
        return {
            "messages": response.get("messages", []),
            "next_page_token": response.get("nextPageToken"),
            "result_size_estimate": response.get("resultSizeEstimate", 0),
        }

    def get_message(self, service: Any, message_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch and normalize a Gmail message.

        Args:
            service (Any): Authenticated Gmail service.
            message_id (str): Gmail message ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Normalized message.
        """
        response = execute_request(service.users().messages().get(userId="me", id=message_id, format="full"))
        return normalize_message(response, include_body=include_body)

    def get_thread(self, service: Any, thread_id: str, include_body: bool = True) -> dict[str, Any]:
        """
        Fetch and normalize a Gmail thread.

        Args:
            service (Any): Authenticated Gmail service.
            thread_id (str): Gmail thread ID.
            include_body (bool): Whether to include decoded body text.

        Returns:
            dict[str, Any]: Normalized thread.
        """
        response = execute_request(service.users().threads().get(userId="me", id=thread_id, format="full"))
        return {
            "id": response.get("id"),
            "history_id": response.get("historyId"),
            "messages": [
                normalize_message(message, include_body=include_body) for message in response.get("messages", [])
            ],
        }

    def create_draft(self, service: Any, message: dict[str, Any]) -> dict[str, Any]:
        """
        Create a Gmail draft.

        Args:
            service (Any): Authenticated Gmail service.
            message (dict[str, Any]): Message fields.

        Returns:
            dict[str, Any]: Gmail draft response.
        """
        raw_message = build_raw_message(message)
        body = {"message": {"raw": raw_message}}
        if message.get("thread_id"):
            body["message"]["threadId"] = message["thread_id"]
        return execute_request(service.users().drafts().create(userId="me", body=body))

    def send_draft(self, service: Any, draft_id: str) -> dict[str, Any]:
        """
        Send an existing Gmail draft.

        Args:
            service (Any): Authenticated Gmail service.
            draft_id (str): Gmail draft ID.

        Returns:
            dict[str, Any]: Gmail send response.
        """
        return execute_request(service.users().drafts().send(userId="me", body={"id": draft_id}))

    def send_message(self, service: Any, message: dict[str, Any]) -> dict[str, Any]:
        """
        Send a Gmail message.

        Args:
            service (Any): Authenticated Gmail service.
            message (dict[str, Any]): Message fields.

        Returns:
            dict[str, Any]: Gmail send response.
        """
        raw_message = build_raw_message(message)
        body = {"raw": raw_message}
        if message.get("thread_id"):
            body["threadId"] = message["thread_id"]
        return execute_request(service.users().messages().send(userId="me", body=body))

    def modify_labels(
        self,
        service: Any,
        message_id: str,
        add_label_ids: list[str],
        remove_label_ids: list[str],
    ) -> dict:
        """
        Modify labels on a Gmail message.

        Args:
            service (Any): Authenticated Gmail service.
            message_id (str): Gmail message ID.
            add_label_ids (list[str]): Label IDs to add.
            remove_label_ids (list[str]): Label IDs to remove.

        Returns:
            dict: Gmail modify response.
        """
        body = {"addLabelIds": add_label_ids, "removeLabelIds": remove_label_ids}
        return execute_request(service.users().messages().modify(userId="me", id=message_id, body=body))

    def trash_message(self, service: Any, message_id: str) -> dict:
        """
        Move a Gmail message to trash.

        Args:
            service (Any): Authenticated Gmail service.
            message_id (str): Gmail message ID.

        Returns:
            dict: Gmail trash response.
        """
        return execute_request(service.users().messages().trash(userId="me", id=message_id))

    def _flow(self, code_verifier: str | None = None) -> Flow:
        """
        Create a Google OAuth web-server flow.

        Returns:
            Flow: Configured OAuth flow.
        """
        client_config = {
            "web": {
                "client_id": self.config.google_client_id,
                "client_secret": self.config.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [self.config.google_redirect_uri],
            }
        }
        flow = Flow.from_client_config(
            client_config,
            scopes=self.config.oauth_scopes,
            code_verifier=code_verifier,
            autogenerate_code_verifier=False,
        )
        flow.redirect_uri = self.config.google_redirect_uri
        return flow


def execute_request(request: Any) -> dict[str, Any]:
    """
    Execute a Google API request and sanitize failures.

    Args:
        request (Any): Google API request object.

    Returns:
        dict[str, Any]: Google API response.

    Raises:
        GmailClientError: Raised when the API call fails.
    """
    try:
        return request.execute()
    except HttpError as exc:
        status = getattr(exc.resp, "status", "unknown")
        raise GmailClientError(f"Gmail API request failed with status {status}", f"google_http_{status}") from exc


def build_raw_message(message: dict[str, Any]) -> str:
    """
    Build a base64url Gmail raw message.

    Args:
        message (dict[str, Any]): Message fields.

    Returns:
        str: Base64url encoded RFC 2822 message.
    """
    email_message = EmailMessage()
    email_message["To"] = ", ".join(message.get("to") or [])
    if message.get("cc"):
        email_message["Cc"] = ", ".join(message["cc"])
    if message.get("bcc"):
        email_message["Bcc"] = ", ".join(message["bcc"])
    email_message["Subject"] = message["subject"]
    email_message.set_content(message["body"])
    return base64.urlsafe_b64encode(email_message.as_bytes()).decode("utf-8")


def normalize_message(message: dict[str, Any], include_body: bool = True) -> dict[str, Any]:
    """
    Normalize a Gmail message response.

    Args:
        message (dict[str, Any]): Gmail API message response.
        include_body (bool): Whether decoded body text should be included.

    Returns:
        dict[str, Any]: Normalized message fields.
    """
    payload = message.get("payload", {})
    return {
        "id": message.get("id"),
        "thread_id": message.get("threadId"),
        "label_ids": message.get("labelIds", []),
        "snippet": message.get("snippet"),
        "history_id": message.get("historyId"),
        "internal_date": message.get("internalDate"),
        "headers": normalize_headers(payload.get("headers", [])),
        "body": extract_body_text(payload) if include_body else None,
        "attachments": extract_attachments(payload),
    }


def normalize_headers(headers: list[dict[str, str]]) -> dict[str, str]:
    """
    Normalize Gmail headers into a dictionary.

    Args:
        headers (list[dict[str, str]]): Gmail header objects.

    Returns:
        dict[str, str]: Header names mapped to values.
    """
    wanted = {"from", "to", "cc", "bcc", "subject", "date", "message-id", "in-reply-to", "references"}
    return {header["name"]: header.get("value", "") for header in headers if header.get("name", "").lower() in wanted}


def extract_body_text(payload: dict[str, Any]) -> str:
    """
    Extract plain or HTML body text from a Gmail payload.

    Args:
        payload (dict[str, Any]): Gmail message payload.

    Returns:
        str: Decoded body content when available.
    """
    parts = flatten_parts(payload)
    plain_parts = [decode_part(part) for part in parts if part.get("mimeType") == "text/plain"]
    if plain_parts:
        return "\n".join(part for part in plain_parts if part)
    html_parts = [decode_part(part) for part in parts if part.get("mimeType") == "text/html"]
    return "\n".join(part for part in html_parts if part)


def extract_attachments(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Extract attachment metadata without downloading attachment bodies.

    Args:
        payload (dict[str, Any]): Gmail message payload.

    Returns:
        list[dict[str, Any]]: Attachment metadata.
    """
    attachments = []
    for part in flatten_parts(payload):
        body = part.get("body", {})
        if body.get("attachmentId"):
            attachments.append(
                {
                    "filename": part.get("filename"),
                    "mime_type": part.get("mimeType"),
                    "attachment_id": body.get("attachmentId"),
                    "size": body.get("size"),
                }
            )
    return attachments


def flatten_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Flatten nested Gmail MIME parts.

    Args:
        payload (dict[str, Any]): Gmail payload or MIME part.

    Returns:
        list[dict[str, Any]]: Flattened parts including the root payload.
    """
    parts = [payload]
    for child in payload.get("parts", []) or []:
        parts.extend(flatten_parts(child))
    return parts


def decode_part(part: dict[str, Any]) -> str:
    """
    Decode a Gmail MIME part body.

    Args:
        part (dict[str, Any]): Gmail MIME part.

    Returns:
        str: UTF-8 decoded body text.
    """
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")
