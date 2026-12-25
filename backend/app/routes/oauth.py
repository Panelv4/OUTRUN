"""OAuth 2.0 connect flows for Gmail, X, YouTube, Instagram.

GET /api/oauth/{provider}/authorize  → redirects the operator to the provider
GET /api/oauth/{provider}/callback   → exchanges code, encrypts + stores token
GET /api/oauth/status                → which providers are connected

PKCE (X) and state are kept in a short-lived server-side dict; for multi-
instance deployments move them to Redis (key: oauth:state:<state>).
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
import urllib.parse as up

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.services import oauth as oauth_svc

router = APIRouter(prefix="/api/oauth", tags=["oauth"])
settings = get_settings()

_pending: dict[str, dict] = {}  # state → {provider, verifier, exp}


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


_GOOGLE_SCOPES = {
    "gmail": ["https://www.googleapis.com/auth/gmail.send",
              "https://www.googleapis.com/auth/gmail.readonly",
              "https://www.googleapis.com/auth/gmail.modify"],
    "youtube": ["https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.readonly",
                "https://www.googleapis.com/auth/yt-analytics.readonly"],
}


@router.get("/status")
async def status(session: AsyncSession = Depends(get_session)):
    out = {}
    for p in ("gmail", "x", "youtube", "instagram"):
        tok = await oauth_svc.load_token(session, p)
        out[p] = {"connected": bool(tok),
                  "expires_at": tok.get("expires_at") if tok else None}
    return out


@router.get("/{provider}/authorize", response_class=RedirectResponse)
async def authorize(provider: str):
    state = secrets.token_urlsafe(16)
    entry = {"provider": provider, "exp": time.time() + 600, "verifier": None}
    _pending[state] = entry

    if provider in ("gmail", "youtube"):
        client_id = settings.gmail_client_id if provider == "gmail" else settings.youtube_client_id
        redirect = settings.gmail_redirect_uri if provider == "gmail" else settings.youtube_redirect_uri
        params = {
            "client_id": client_id, "response_type": "code",
            "redirect_uri": redirect, "scope": " ".join(_GOOGLE_SCOPES[provider]),
            "access_type": "offline", "prompt": "consent", "state": state,
        }
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + up.urlencode(params)
    elif provider == "x":
        verifier, challenge = _pkce_pair()
        entry["verifier"] = verifier
        params = {
            "response_type": "code", "client_id": settings.x_client_id,
            "redirect_uri": settings.x_redirect_uri, "scope": settings.x_scopes,
            "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        url = "https://twitter.com/i/oauth2/authorize?" + up.urlencode(params)
    elif provider == "instagram":
        params = {
            "client_id": settings.instagram_client_id,
            "redirect_uri": settings.instagram_redirect_uri,
            "scope": " ".join(settings.instagram_scopes.split()) if hasattr(settings, "instagram_scopes") else
                     "instagram_basic,instagram_content_publish,instagram_manage_insights,pages_show_list",
            "response_type": "code", "state": state,
        }
        url = "https://www.facebook.com/v19.0/dialog/oauth?" + up.urlencode(params)
    else:
        raise HTTPException(404, f"Unknown provider {provider}")
    return RedirectResponse(url)


async def _exchange(provider: str, code: str, verifier: str | None) -> dict:
    async with httpx.AsyncClient(timeout=60) as c:
        if provider in ("gmail", "youtube"):
            data = {
                "code": code,
                "client_id": settings.gmail_client_id if provider == "gmail" else settings.youtube_client_id,
                "client_secret": settings.gmail_client_secret if provider == "gmail" else settings.youtube_client_secret,
                "redirect_uri": settings.gmail_redirect_uri if provider == "gmail" else settings.youtube_redirect_uri,
                "grant_type": "authorization_code",
            }
            r = await c.post("https://oauth2.googleapis.com/token", data=data)
        elif provider == "x":
            headers = {}
            if settings.x_client_secret:
                basic = base64.b64encode(
                    f"{settings.x_client_id}:{settings.x_client_secret}".encode()).decode()
                headers = {"Authorization": f"Basic {basic}"}
            data = {"code": code, "grant_type": "authorization_code",
                    "redirect_uri": settings.x_redirect_uri,
                    "code_verifier": verifier or ""}
            r = await c.post("https://api.twitter.com/2/oauth2/token",
                             data=data, headers=headers)
        elif provider == "instagram":
            r = await c.get("https://graph.facebook.com/v19.0/oauth/access_token", params={
                "client_id": settings.instagram_client_id,
                "client_secret": settings.instagram_client_secret,
                "redirect_uri": settings.instagram_redirect_uri, "code": code})
            data = r.json()
            # short-lived → long-lived exchange
            if data.get("access_token"):
                r2 = await c.get("https://graph.facebook.com/v19.0/oauth/access_token", params={
                    "grant_type": "fb_exchange_token",
                    "client_id": settings.instagram_client_id,
                    "client_secret": settings.instagram_client_secret,
                    "fb_exchange_token": data["access_token"]})
                data = r2.json()
            data["expires_at"] = int(time.time()) + data.get("expires_in", 5184000)
            return data
        else:
            raise HTTPException(404, provider)
        r.raise_for_status()
        data = r.json()
    data["expires_at"] = int(time.time()) + data.get("expires_in", 3600)
    return data


@router.get("/{provider}/callback")
async def callback(provider: str, code: str | None = None, state: str | None = None,
                   session: AsyncSession = Depends(get_session)):
    entry = _pending.pop(state or "", None)
    if not entry:
        raise HTTPException(400, "Invalid or expired OAuth state. Restart from dashboard.")
    if not code:
        raise HTTPException(400, "Missing authorization code.")
    token = await _exchange(provider, code, entry.get("verifier"))
    await oauth_svc.save_token(session, provider, token,
                               scopes=(token.get("scope") or "").split())
    dashboard = f"{settings.web_base_url}/settings?connected={provider}"
    return RedirectResponse(dashboard)
