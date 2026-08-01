"""Security helpers for encryption and HTTP token checks."""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Mapping

from cryptography.fernet import Fernet, InvalidToken


class TokenCipher:
    """Encrypt and decrypt OAuth refresh tokens."""

    def __init__(self, key_material: str) -> None:
        """
        Create a token cipher.

        Args:
            key_material (str): Fernet key or arbitrary passphrase.
        """
        self._fernet = Fernet(normalize_fernet_key(key_material))

    def encrypt(self, value: str) -> str:
        """
        Encrypt a plaintext string.

        Args:
            value (str): Plaintext value.

        Returns:
            str: URL-safe encrypted token.
        """
        return self._fernet.encrypt(value.encode("utf-8")).decode("utf-8")

    def decrypt(self, value: str) -> str:
        """
        Decrypt an encrypted string.

        Args:
            value (str): Encrypted token.

        Returns:
            str: Plaintext value.

        Raises:
            ValueError: Raised when the ciphertext cannot be decrypted.
        """
        try:
            return self._fernet.decrypt(value.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored token") from exc


def normalize_fernet_key(key_material: str) -> bytes:
    """
    Convert key material into a Fernet-compatible key.

    Args:
        key_material (str): Fernet key or passphrase.

    Returns:
        bytes: Fernet-compatible key.
    """
    raw_value = key_material.encode("utf-8")
    try:
        Fernet(raw_value)
        return raw_value
    except (ValueError, TypeError):
        digest = hashlib.sha256(raw_value).digest()
        return base64.urlsafe_b64encode(digest)


def constant_time_equals(left: str, right: str) -> bool:
    """
    Compare two strings without leaking timing information.

    Args:
        left (str): First string.
        right (str): Second string.

    Returns:
        bool: True when the strings match.
    """
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def extract_bearer_token(headers: Mapping[str, str]) -> str | None:
    """
    Extract a bearer token from HTTP headers.

    Args:
        headers (Mapping[str, str]): HTTP request headers.

    Returns:
        str | None: Bearer token when one is present.
    """
    value = headers.get("authorization") or headers.get("Authorization")
    if not value:
        return None
    scheme, _, token = value.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token
