"""Instagram Graph API — publish Reels/Posts and read Insights.

Requires a Business/Creator IG account linked to a Facebook Page.
"""
from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import oauth

settings = get_settings()
IG_API = "https://graph.instagram.com"
FB_API = "https://graph.facebook.com/v19.0"


async def _ig_token(session: AsyncSession) -> str:
    tok = await oauth.get_valid_token(session, "instagram")
    if not tok:
        raise RuntimeError("Instagram not authorised. Connect account in dashboard.")
    return tok["access_token"]


async def _account_id() -> str:
    if not settings.instagram_business_account_id:
        raise RuntimeError("INSTAGRAM_BUSINESS_ACCOUNT_ID not configured.")
    return settings.instagram_business_account_id


async def publish_reel(session: AsyncSession, *, video_url: str, caption: str,
                       share_to_feed: bool = True) -> str:
    """Publish a Reel from an already-uploaded public video_url.

    (Caller uploads the file to a public/CDN URL first, or uses the two-step
    media-upload + publish flow against the Graph container.)
    """
    token = await _ig_token(session)
    ig_id = await _account_id()
    async with httpx.AsyncClient(timeout=120) as c:
        # create container
        r = await c.post(f"{IG_API}/{ig_id}/media",
                         params={"media_type": "REEL", "video_url": video_url,
                                 "caption": caption, "share_to_feed": share_to_feed,
                                 "access_token": token})
        r.raise_for_status()
        container = r.json()["id"]
        # poll until ready
        for _ in range(20):
            st = await c.get(f"{IG_API}/{container}",
                             params={"fields": "status_code",
                                     "access_token": token})
            if st.json().get("status_code") == "FINISHED":
                break
        pub = await c.post(f"{IG_API}/{ig_id}/media_publish",
                           params={"creation_id": container,
                                   "access_token": token})
        pub.raise_for_status()
        return pub.json()["id"]


async def get_insights(session: AsyncSession, media_id: str) -> dict:
    """Read Reels insights: avg watch time, plays, saves, shares, reach."""
    token = await _ig_token(session)
    metrics = "ig_reels_avg_watch_time,plays,save,shares,reach,likes"
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(f"{IG_API}/{media_id}/insights",
                        params={"metric": metrics, "access_token": token})
        r.raise_for_status()
        return r.json()


def compute_ig_dropoffs(insights: dict) -> list[dict]:
    """Approximate drop-off using avg_watch_time / plays ratio."""
    data = {d["name"]: d for d in insights.get("data", [])}
    avg = data.get("ig_reels_avg_watch_time", {}).get("values", [{}])
    plays = data.get("plays", {}).get("values", [{}])
    avg_watch = (avg[0].get("value") or 0) if avg else 0
    play_n = (plays[0].get("value") or 0) if plays else 0
    # No fine-grained curve from IG; emit a single completion signal.
    return [{
        "avg_watch_time_s": avg_watch,
        "plays": play_n,
        "completion_proxy": round(avg_watch / max(play_n, 1), 3),
        "saves": data.get("save", {}).get("values", [{}])[0].get("value", 0),
        "shares": data.get("shares", {}).get("values", [{}])[0].get("value", 0),
    }]
