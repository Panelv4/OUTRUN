"""OAuth 2.0 token store + auto-refresh.

Encrypted at rest (Fernet, see crypto.py) per guardrail #3. Handles token
refresh for Google (Gmail/YouTube), X, and Instagram.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.crypto import decrypt_json, encrypt_json
from app.models import OAuthToken

settings = get_settings()

# ── Provider token endpoints ─────────────────────────────────────────────────
_TOKEN_URLS = {
    "google": "https://oauth2.googleapis.com/token",
    "x": "https://api.twitter.com/2/oauth2/token",
    "instagram": "https://graph.facebook.com/v19.0/oauth/access_token",
}
_PROVIDER_KIND = {  # map our provider names -> token-url key
    "gmail": "google", "youtube": "google",
    "x": "x", "instagram": "instagram",
}


async def _find_token_row(session: AsyncSession, provider: str,
                            account_ref: str) -> OAuthToken | None:
    res = await session.execute(
        select(OAuthToken).where(OAuthToken.provider == provider,
                                 OAuthToken.account_ref == account_ref))
    return res.scalar_one_or_none()


async def save_token(session: AsyncSession, provider: str,
                     token: dict[str, Any], scopes: list[str] | None = None,
                     account_ref: str = "default") -> None:
    enc = encrypt_json(token)
    row = await _find_token_row(session, provider, account_ref)
    if row:
        row.enc_token = enc
        row.scopes = scopes or token.get("scope", "").split() or row.scopes
        row.expires_at = datetime.fromtimestamp(token["expires_at"], tz=timezone.utc) \
            if token.get("expires_at") else None
        row.refreshed_at = datetime.now(timezone.utc)
    else:
        session.add(OAuthToken(
            provider=provider, account_ref=account_ref, enc_token=enc,
            scopes=scopes or token.get("scope", "").split() or [],
            expires_at=datetime.fromtimestamp(token["expires_at"], tz=timezone.utc)
            if token.get("expires_at") else None,
        ))
    await session.commit()


async def load_token(session: AsyncSession, provider: str,
                     account_ref: str = "default") -> dict[str, Any] | None:
    row = await _find_token_row(session, provider, account_ref)
    if not row:
        return None
    return decrypt_json(row.enc_token)


async def _refresh_google(token: dict) -> dict:
    creds = {
        "client_id": settings.gmail_client_id or settings.youtube_client_id,
        "client_secret": settings.gmail_client_secret or settings.youtube_client_secret,
        "refresh_token": token.get("refresh_token"),
        "grant_type": "refresh_token",
    }
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(_TOKEN_URLS["google"], data=creds)
        r.raise_for_status()
        data = r.json()
    token.update({
        "access_token": data["access_token"],
        "expires_at": int(time.time()) + data.get("expires_in", 3600),
    })
    if "refresh_token" in data:
        token["refresh_token"] = data["refresh_token"]
    return token


async def _refresh_x(token: dict) -> dict:
    creds = {
        "client_id": settings.x_client_id,
        "refresh_token": token.get("refresh_token"),
        "grant_type": "refresh_token",
    }
    # X requires Basic auth with client_id:client_secret for confidential apps.
    auth = None
    if settings.x_client_secret:
        import base64
        basic = base64.b64encode(
            f"{settings.x_client_id}:{settings.x_client_secret}".encode()
        ).decode()
        auth = {"Authorization": f"Basic {basic}"}
    async with httpx.AsyncClient(timeout=30, headers=auth) as c:
        r = await c.post(_TOKEN_URLS["x"], data=creds)
        r.raise_for_status()
        data = r.json()
    token.update({
        "access_token": data["access_token"],
        "expires_at": int(time.time()) + data.get("expires_in", 7200),
    })
    if "refresh_token" in data:
        token["refresh_token"] = data["refresh_token"]
    return token


async def _refresh_instagram(token: dict) -> dict:
    # Instagram/IG uses long-lived tokens; refresh == exchange.
    params = {
        "grant_type": "fb_exchange_token",
        "client_id": settings.instagram_client_id,
        "client_secret": settings.instagram_client_secret,
        "fb_exchange_token": token["access_token"],
    }
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(_TOKEN_URLS["instagram"], params=params)
        r.raise_for_status()
        data = r.json()
    token.update({
        "access_token": data["access_token"],
        "expires_at": int(time.time()) + data.get("expires_in", 5184000),
    })
    return token


_REFRESHERS = {"google": _refresh_google, "x": _refresh_x, "instagram": _refresh_instagram}


async def get_valid_token(session: AsyncSession, provider: str) -> dict | None:
    """Load token, refresh if expired, persist refresh, return usable token."""
    token = await load_token(session, provider)
    if not token:
        return None
    kind = _PROVIDER_KIND.get(provider)
    expires_at = token.get("expires_at", 0)
    if expires_at and time.time() < expires_at - 60:
        return token  # still valid
    refresher = _REFRESHERS.get(kind)
    if not refresher or not token.get("refresh_token"):
        return token  # can't refresh; return best-effort
    token = await refresher(token)
    await save_token(session, provider, token)
    return token
