"""X (Twitter) API v2 integration (OAuth 2.0 PKCE).

Posting, mentions polling, and DM sending/reading. Rate limited by the caller.
"""
from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import oauth

settings = get_settings()
X_API = "https://api.twitter.com/2"


async def _auth_headers(session: AsyncSession) -> dict:
    tok = await oauth.get_valid_token(session, "x")
    if not tok:
        raise RuntimeError("X not authorised. Connect account in dashboard.")
    return {"Authorization": f"Bearer {tok['access_token']}"}


async def post_tweet(session: AsyncSession, text: str,
                     reply_to_id: str | None = None) -> str:
    body: dict = {"text": text}
    if reply_to_id:
        body["reply"] = {"in_reply_to_tweet_id": reply_to_id}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{X_API}/tweets", headers=await _auth_headers(session),
                         json=body)
        r.raise_for_status()
        return r.json()["data"]["id"]


async def get_mentions(session: AsyncSession, user_id: str,
                       max_results: int = 50) -> list[dict]:
    async with httpx.AsyncClient(timeout=60) as c:
        h = await _auth_headers(session)
        r = await c.get(
            f"{X_API}/users/{user_id}/mentions",
            headers=h,
            params={"max_results": max_results,
                    "tweet.fields": "in_reply_to_user_id,conversation_id,created_at",
                    "expansions": "author_id", "user.fields": "username"},
        )
        r.raise_for_status()
        return r.json().get("data", [])


async def get_dm_events(session: AsyncSession, max_results: int = 50) -> list[dict]:
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(f"{X_API}/dm_events",
                        headers=await _auth_headers(session),
                        params={"event_types": "MessageCreate",
                                "max_results": max_results})
        r.raise_for_status()
        return r.json().get("data", [])


async def send_dm(session: AsyncSession, participant_id: str, text: str) -> str:
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(
            f"{X_API}/dm_conversations/with/{participant_id}/messages",
            headers=await _auth_headers(session),
            json={"text": text},
        )
        r.raise_for_status()
        return r.json()["data"]["dm_event_id"]
