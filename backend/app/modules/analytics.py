"""Module 4 — Audience Retention Feedback Loop.

Scheduled pulls at 24h / 72h / 7d post-publish from YouTube Analytics
(elapsedVideoTimeRatio, audienceWatchRatio) and Instagram Insights
(avg_watch_time, plays, saves, shares). Detects drop-off timestamps, writes
actionable imperative learnings into content_learnings (with embeddings), and
content.py injects the top learnings into the next script + render prompt.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.config import get_settings
from app.models import (
    Channel, ContentCalendar, ContentLearning, ContentStatus, RetentionSnapshot,
)
from app.services import instagram as ig_svc
from app.services import youtube as yt_svc

settings = get_settings()
log = logging.getLogger("outrun.analytics")


async def _pull_youtube(session: AsyncSession, cal: ContentCalendar) -> tuple[dict, list[dict]]:
    end = datetime.now(timezone.utc).date().isoformat()
    start = (datetime.now(timezone.utc).date() - timedelta(days=28)).isoformat()
    data = await yt_svc.get_retention(session, video_id=cal.platform_post_id or "",
                                     start_date=start, end_date=end)
    if not data:
        return {}, []
    return data, yt_svc.detect_dropoffs(data)


async def _pull_instagram(session: AsyncSession, cal: ContentCalendar) -> tuple[dict, list[dict]]:
    data = await ig_svc.get_insights(session, cal.platform_post_id or "")
    return data, ig_svc.compute_ig_dropoffs(data)


_PULLERS = {Channel.youtube: _pull_youtube, Channel.instagram: _pull_instagram}


async def derive_learnings(session: AsyncSession, cal: ContentCalendar,
                           snapshot: RetentionSnapshot) -> list[ContentLearning]:
    """Turn raw retention/dropoff evidence into imperative, reusable learnings."""
    system = (
        "You analyse short-form video retention and output ONLY JSON: "
        '{"learnings": [{"learning": str, "strength": 0..1}]}. Each learning must '
        "be one imperative, reusable editing/scripting rule (e.g. 'Start with raw "
        "live demo footage at 0.0s, never a logo intro'). Ground every rule in "
        "the evidence percentages/timestamps. Max 4 learnings."
    )
    user = (
        f"TITLE: {cal.title}\nHOOK: {cal.hook}\nSCRIPT (first 2000 chars): "
        f"{(cal.script or '')[:2000]}\nMETRICS: {snapshot.metrics}\n"
        f"DROP-OFFS: {snapshot.dropoff_events}"
    )
    try:
        out = await llm.chat_json(system, user, temperature=0.2, max_tokens=800)
    except Exception as exc:
        log.warning("Learning derivation failed cal=%s: %s", cal.id, exc)
        return []
    rows: list[ContentLearning] = []
    for item in out.get("learnings", [])[:4]:
        text = item.get("learning", "").strip()
        if not text:
            continue
        row = ContentLearning(
            product_id=cal.product_id, learning=text,
            evidence={"calendar_id": cal.id, "snapshot_id": snapshot.id,
                      "metrics": snapshot.metrics,
                      "dropoff_events": snapshot.dropoff_events},
            strength=float(item.get("strength", 0.5)),
        )
        try:
            vecs = await llm.embed([text])
            if vecs:
                row.embedding = vecs[0]
        except Exception:
            pass
        session.add(row)
        rows.append(row)
    await session.commit()
    return rows


async def pull_retention(session: AsyncSession, calendar_id: int,
                         age_hours: int) -> RetentionSnapshot | None:
    cal = await session.get(ContentCalendar, calendar_id)
    if not cal or not cal.platform_post_id or cal.channel not in _PULLERS:
        return None
    existing = (await session.execute(
        select(RetentionSnapshot).where(
            RetentionSnapshot.calendar_id == calendar_id,
            RetentionSnapshot.age_hours == age_hours,
            RetentionSnapshot.platform == cal.channel.value)
    )).scalar_one_or_none()
    if existing:
        return existing
    metrics, drops = await _PULLERS[cal.channel](session, cal)
    snap = RetentionSnapshot(
        calendar_id=calendar_id, channel=cal.channel, age_hours=age_hours,
        platform=cal.channel.value, metrics=metrics, dropoff_events=drops)
    session.add(snap)
    await session.commit()
    await session.refresh(snap)
    await derive_learnings(session, cal, snap)
    return snap


async def pull_due(session: AsyncSession) -> dict:
    """Pull every snapshot whose 24h/72h/7d boundary just passed."""
    now = datetime.now(timezone.utc)
    out = {"pulled": 0}
    items = (await session.execute(
        select(ContentCalendar).where(
            ContentCalendar.status == ContentStatus.published,
            ContentCalendar.platform_post_id.is_not(None),
            ContentCalendar.channel.in_([Channel.youtube, Channel.instagram]))
    )).scalars().all()
    for cal in items:
        if not cal.published_at:
            continue
        age_h = (now - cal.published_at).total_seconds() / 3600
        for boundary in settings.retention_pull_hours_list:
            if age_h >= boundary:
                snap = await pull_retention(session, cal.id, boundary)
                if snap:
                    out["pulled"] += 1
    return out


async def get_top_learnings(session: AsyncSession, product_id: int | None,
                            query: str | None = None,
                            limit: int = 6) -> list[ContentLearning]:
    """Active learnings, semantic-first when a query embedding is available,
    otherwise strongest-first. Injected verbatim into content.generate_script."""
    stmt = select(ContentLearning).where(ContentLearning.active.is_(True))
    if product_id:
        stmt = stmt.where(ContentLearning.product_id == product_id)
    if query:
        try:
            vec = (await llm.embed([query]))[0]
            stmt = stmt.where(ContentLearning.embedding.is_not(None)).order_by(
                ContentLearning.embedding.cosine_distance(vec)).limit(limit)
            rows = (await session.execute(stmt)).scalars().all()
            if rows:
                return rows
        except Exception as exc:
            log.warning("Semantic learning retrieval fell back: %s", exc)
    stmt = stmt.order_by(ContentLearning.strength.desc(),
                         ContentLearning.created_at.desc()).limit(limit)
    return (await session.execute(stmt)).scalars().all()
