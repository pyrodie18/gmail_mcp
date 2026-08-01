"""Database access layer for Gmail MCP state."""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from gmail_mcp.models import Account, Base, PendingAction
from gmail_mcp.security import TokenCipher


class Store:
    """Persist accounts and pending actions."""

    def __init__(self, database_url: str, cipher: TokenCipher) -> None:
        """
        Create a store.

        Args:
            database_url (str): SQLAlchemy database URL.
            cipher (TokenCipher): Token cipher used for refresh-token encryption.
        """
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine = create_engine(database_url, connect_args=connect_args)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        self.cipher = cipher

    def initialize(self) -> None:
        """
        Create database tables if they do not already exist.

        Returns:
            None: Tables are created in the configured database.
        """
        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """
        Open a database session with commit/rollback handling.

        Yields:
            Iterator[Session]: Active SQLAlchemy session.
        """
        db_session = self.session_factory()
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise
        finally:
            db_session.close()

    def upsert_account(
        self,
        alias: str,
        email: str,
        scopes: tuple[str, ...],
        refresh_token: str,
        token_status: str = "valid",
    ) -> dict[str, Any]:
        """
        Create or update a Gmail account record.

        Args:
            alias (str): Human-friendly account alias.
            email (str): Gmail email address.
            scopes (tuple[str, ...]): Granted OAuth scopes.
            refresh_token (str): OAuth refresh token.
            token_status (str): Current token validation status.

        Returns:
            dict[str, Any]: Sanitized account dictionary.
        """
        encrypted_token = self.cipher.encrypt(refresh_token)
        with self.session() as db_session:
            account = db_session.scalar(select(Account).where(Account.alias == alias))
            if account is None:
                account = Account(
                    alias=alias,
                    email=email,
                    scopes=" ".join(scopes),
                    encrypted_refresh_token=encrypted_token,
                )
                db_session.add(account)
            else:
                account.email = email
                account.scopes = " ".join(scopes)
                account.encrypted_refresh_token = encrypted_token
            account.token_status = token_status
            account.last_validation_at = datetime.now(timezone.utc)
            db_session.flush()
            return sanitize_account(account)

    def list_accounts(self) -> list[dict[str, Any]]:
        """
        List configured Gmail accounts.

        Returns:
            list[dict[str, Any]]: Sanitized account dictionaries.
        """
        with self.session() as db_session:
            accounts = db_session.scalars(select(Account).order_by(Account.alias)).all()
            return [sanitize_account(account) for account in accounts]

    def get_account(self, alias: str) -> Account:
        """
        Fetch an account by alias.

        Args:
            alias (str): Account alias.

        Returns:
            Account: Matching account.

        Raises:
            KeyError: Raised when no account exists for the alias.
        """
        with self.session() as db_session:
            account = db_session.scalar(select(Account).where(Account.alias == alias))
            if account is None:
                raise KeyError(f"Unknown Gmail account alias: {alias}")
            db_session.expunge(account)
            return account

    def remove_account(self, alias: str) -> bool:
        """
        Remove an account by alias.

        Args:
            alias (str): Account alias.

        Returns:
            bool: True when an account was removed.
        """
        with self.session() as db_session:
            account = db_session.scalar(select(Account).where(Account.alias == alias))
            if account is None:
                return False
            db_session.delete(account)
            return True

    def decrypt_refresh_token(self, account: Account) -> str:
        """
        Decrypt a stored account refresh token.

        Args:
            account (Account): Stored account record.

        Returns:
            str: Plaintext refresh token.
        """
        return self.cipher.decrypt(account.encrypted_refresh_token)

    def update_token_status(self, alias: str, status: str) -> None:
        """
        Update an account token status.

        Args:
            alias (str): Account alias.
            status (str): New token status.

        Returns:
            None: The account record is updated when it exists.
        """
        with self.session() as db_session:
            account = db_session.scalar(select(Account).where(Account.alias == alias))
            if account is not None:
                account.token_status = status
                account.last_validation_at = datetime.now(timezone.utc)

    def create_pending_action(
        self,
        action_type: str,
        account_alias: str,
        summary: str,
        payload: dict[str, Any],
    ) -> dict:
        """
        Store a pending write action.

        Args:
            action_type (str): Action type name.
            account_alias (str): Account alias.
            summary (str): Human-readable action summary.
            payload (dict[str, Any]): JSON-serializable action payload.

        Returns:
            dict: Sanitized pending action dictionary.
        """
        pending = PendingAction(
            id=secrets.token_urlsafe(24),
            action_type=action_type,
            account_alias=account_alias,
            summary=summary,
            payload_json=json.dumps(payload, sort_keys=True),
            status="pending",
        )
        with self.session() as db_session:
            db_session.add(pending)
            db_session.flush()
            return sanitize_pending_action(pending)

    def get_pending_action(self, pending_action_id: str) -> PendingAction:
        """
        Fetch a pending action by ID.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            PendingAction: Matching pending action.

        Raises:
            KeyError: Raised when the ID is unknown.
        """
        with self.session() as db_session:
            pending = db_session.get(PendingAction, pending_action_id)
            if pending is None:
                raise KeyError(f"Unknown pending action: {pending_action_id}")
            db_session.expunge(pending)
            return pending

    def complete_pending_action(self, pending_action_id: str) -> None:
        """
        Mark a pending action as completed.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            None: The action is marked completed.
        """
        self._set_pending_status(pending_action_id, "completed")

    def cancel_pending_action(self, pending_action_id: str) -> None:
        """
        Mark a pending action as cancelled.

        Args:
            pending_action_id (str): Pending action ID.

        Returns:
            None: The action is marked cancelled.
        """
        self._set_pending_status(pending_action_id, "cancelled")

    def _set_pending_status(self, pending_action_id: str, status: str) -> None:
        """
        Set the status of a pending action.

        Args:
            pending_action_id (str): Pending action ID.
            status (str): New status.

        Returns:
            None: The action is updated when present.

        Raises:
            KeyError: Raised when the action does not exist.
        """
        with self.session() as db_session:
            pending = db_session.get(PendingAction, pending_action_id)
            if pending is None:
                raise KeyError(f"Unknown pending action: {pending_action_id}")
            pending.status = status
            pending.completed_at = datetime.now(timezone.utc)


def sanitize_account(account: Account) -> dict[str, Any]:
    """
    Convert an account model into a token-free dictionary.

    Args:
        account (Account): Account model.

    Returns:
        dict[str, Any]: Sanitized account fields.
    """
    return {
        "alias": account.alias,
        "email": account.email,
        "scopes": account.scopes.split(),
        "token_status": account.token_status,
        "last_validation_at": account.last_validation_at.isoformat() if account.last_validation_at else None,
    }


def sanitize_pending_action(pending: PendingAction) -> dict[str, Any]:
    """
    Convert a pending action into a safe dictionary.

    Args:
        pending (PendingAction): Pending action model.

    Returns:
        dict[str, Any]: Sanitized pending action fields.
    """
    return {
        "pending_action_id": pending.id,
        "action_type": pending.action_type,
        "account_alias": pending.account_alias,
        "summary": pending.summary,
        "status": pending.status,
        "created_at": pending.created_at.isoformat() if pending.created_at else None,
    }
