"""Fernet-based encryption for OAuth tokens and secrets at rest.

Guardrail #3: OAuth tokens are stored encrypted (ciphertext only), never plaintext.
"""
from __future__ import annotations

import json
from base64 import urlsafe_b64encode
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

# ---------------------------------------------------------------------------
# Derive a 32-byte Fernet key from the configured TOKEN_ENCRYPTION_KEY so that
# operators can supply any passphrase-style secret.
# ---------------------------------------------------------------------------


def _derive_key() -> bytes:
    raw = (get_settings().secret_key or "outrun").encode()
    hk = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"outrun", info=b"fernet")
    return urlsafe_b64encode(hk.derive(raw))


@lru_cache
def _fernet() -> Fernet:
    return Fernet(_derive_key())


def encrypt_json(payload: dict[str, Any]) -> str:
    """Encrypt a JSON-serialisable object → Fernet token string (text)."""
    token = _fernet().encrypt(json.dumps(payload).encode("utf-8"))
    return token.decode("utf-8")


def decrypt_json(token: str) -> dict[str, Any]:
    """Decrypt a Fernet token string back into a dict (raises on tamper)."""
    try:
        raw = _fernet().decrypt(token.encode("utf-8"))
    except InvalidToken as exc:  # pragma: no cover - defensive
        raise ValueError("Token decryption failed (wrong key or tampered).") from exc
    return json.loads(raw.decode("utf-8"))
