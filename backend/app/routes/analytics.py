"""Retention analytics + content learnings endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import ContentCalendar, ContentLearning, RetentionSnapshot

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/retention")
async def retention(session: AsyncSession = Depends(get_session),
                    calendar_id: int | None = None, limit: int = 100):
    stmt = select(RetentionSnapshot).order_by(
        RetentionSnapshot.created_at.desc()).limit(limit)
    if calendar_id:
        stmt = stmt.where(RetentionSnapshot.calendar_id == calendar_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [{
        "id": r.id, "calendar_id": r.calendar_id, "channel": r.channel.value,
        "age_hours": r.age_hours, "platform": r.platform,
        "metrics": r.metrics, "dropoff_events": r.dropoff_events,
        "created_at": r.created_at,
    } for r in rows]


@router.get("/learnings")
async def learnings(session: AsyncSession = Depends(get_session),
                    product_id: int | None = None, query: str | None = None,
                    limit: int = 20):
    from app.modules.analytics import get_top_learnings
    rows = await get_top_learnings(session, product_id, query=query, limit=limit)
    return [{
        "id": r.id, "product_id": r.product_id, "learning": r.learning,
        "strength": r.strength, "active": r.active, "evidence": r.evidence,
        "created_at": r.created_at,
    } for r in rows]


@router.post("/pull/{calendar_id}")
async def pull(calendar_id: int, age_hours: int = 24,
               session: AsyncSession = Depends(get_session)):
    from app.modules.analytics import pull_retention
    cal = await session.get(ContentCalendar, calendar_id)
    if not cal:
        raise HTTPException(404, "Content not found")
    snap = await pull_retention(session, calendar_id, age_hours)
    if not snap:
        raise HTTPException(400, "Not eligible yet (needs platform_post_id + YT/IG channel).")
    return {"snapshot_id": snap.id, "metrics": snap.metrics,
            "dropoff_events": snap.dropoff_events}
