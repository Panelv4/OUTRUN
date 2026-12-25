"""YouTube Data API v3 (resumable upload) + YouTube Analytics API
(audience retention curves)."""
from __future__ import annotations

import os

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import oauth

settings = get_settings()
YT_DATA = "https://www.googleapis.com/youtube/v3"
YT_ANALYTICS = "https://youtubeanalytics.googleapis.com/v2"


async def _auth_headers(session: AsyncSession) -> dict:
    tok = await oauth.get_valid_token(session, "youtube")
    if not tok:
        raise RuntimeError("YouTube not authorised. Connect account in dashboard.")
    return {"Authorization": f"Bearer {tok['access_token']}"}


async def upload_video(session: AsyncSession, *, file_path: str, title: str,
                       description: str, tags: list[str] | None = None,
                       privacy: str = "private") -> str:
    """Resumable upload. Returns the published video id."""
    meta = {"snippet": {"title": title, "description": description,
                        "tags": tags or [], "categoryId": "28"},
            "status": {"privacyStatus": privacy,
                       "selfDeclaredMadeForKids": False}}
    headers = await _auth_headers(session)
    async with httpx.AsyncClient(timeout=300) as c:
        # 1) initiate
        r = await c.post(
            f"{YT_DATA}/videos?uploadType=resumable&part=snippet,status",
            headers={**headers, "Content-Type": "application/json; charset=UTF-8",
                     "X-Upload-Content-Type": "video/*"},
            json=meta,
        )
        r.raise_for_status()
        upload_url = r.headers["location"]
        # 2) upload bytes
        with open(file_path, "rb") as f:
            data = f.read()
        r2 = await c.put(upload_url, headers={"Content-Type": "video/*"}, content=data)
        r2.raise_for_status()
        return r2.json()["id"]


async def get_retention(session: AsyncSession, *, video_id: str,
                        start_date: str, end_date: str) -> dict | None:
    """Pull audience retention curve from YouTube Analytics v2."""
    params = {
        "ids": f"channel==MINE",
        "startDate": start_date, "endDate": end_date,
        "metrics": "audienceWatchRatio,relativeRetentionPerformance",
        "dimensions": "elapsedVideoTimeRatio",
        "filters": f"video=={video_id}",
        "sort": "elapsedVideoTimeRatio",
    }
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(f"{YT_ANALYTICS}/reports",
                        headers=await _auth_headers(session), params=params)
        if r.status_code == 400:
            return None
        r.raise_for_status()
        return r.json()


def detect_dropoffs(retention: dict, threshold: float = 0.15) -> list[dict]:
    """Find points where audienceWatchRatio drops > threshold between steps."""
    rows = retention.get("rows", [])
    if not rows:
        return []
    drops = []
    for i in range(1, len(rows)):
        ratio_prev = float(rows[i - 1][1])
        ratio_cur = float(rows[i][1])
        delta = ratio_cur - ratio_prev
        if delta <= -threshold:
            drops.append({
                "elapsed_ratio": float(rows[i][0]),
                "delta": round(delta, 3),
                "watch_ratio": round(ratio_cur, 3),
            })
    return drops
