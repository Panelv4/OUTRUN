"""Content calendar endpoints: generate → render → publish."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import ContentCalendar, ContentKind, ContentStatus

router = APIRouter(prefix="/api/content", tags=["content"])


class GenerateRequest(BaseModel):
    product_id: int
    kind: ContentKind = ContentKind.yt_short
    topic_hint: str | None = None


@router.post("/generate", status_code=201)
async def generate(payload: GenerateRequest,
                   session: AsyncSession = Depends(get_session)):
    from app.modules.content import generate_script
    try:
        row = await generate_script(session, payload.product_id, payload.kind,
                                    payload.topic_hint)
    except (LookupError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))
    return _serialize(row)


@router.get("")
async def list_content(session: AsyncSession = Depends(get_session),
                       product_id: int | None = None,
                       status: ContentStatus | None = None, limit: int = 100):
    stmt = select(ContentCalendar).order_by(
        ContentCalendar.id.desc()).limit(limit)
    if product_id:
        stmt = stmt.where(ContentCalendar.product_id == product_id)
    if status:
        stmt = stmt.where(ContentCalendar.status == status)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize(r) for r in rows]


@router.get("/{calendar_id}")
async def get_content(calendar_id: int,
                      session: AsyncSession = Depends(get_session)):
    row = await session.get(ContentCalendar, calendar_id)
    if not row:
        raise HTTPException(404, "Content not found")
    return _serialize(row, full=True)


@router.post("/{calendar_id}/render")
async def render(calendar_id: int,
                 session: AsyncSession = Depends(get_session)):
    from app.modules.content import render_vertical_video
    try:
        r = await render_vertical_video(session, calendar_id)
    except (LookupError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))
    return {"render_id": r.id, "video_path": r.video_path,
            "audio_path": r.audio_path, "caption_path": r.caption_path,
            "thumbnail_path": r.thumbnail_path, "duration_s": r.duration_s}


@router.post("/{calendar_id}/approve")
async def approve(calendar_id: int,
                  session: AsyncSession = Depends(get_session)):
    """Human-approval gate: ready → scheduled (due now)."""
    row = await session.get(ContentCalendar, calendar_id)
    if not row:
        raise HTTPException(404, "Content not found")
    from datetime import datetime, timezone
    row.status = ContentStatus.scheduled
    row.scheduled_at = datetime.now(timezone.utc)
    await session.commit()
    return _serialize(row)


@router.post("/{calendar_id}/publish")
async def publish(calendar_id: int, public_video_url: str | None = None,
                  session: AsyncSession = Depends(get_session)):
    from app.modules.content import publish_content
    try:
        post_id = await publish_content(session, calendar_id,
                                        public_video_url=public_video_url)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except (LookupError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))
    return {"calendar_id": calendar_id, "platform_post_id": post_id}


def _serialize(r: ContentCalendar, full: bool = False) -> dict:
    out = {
        "id": r.id, "product_id": r.product_id, "kind": r.kind.value,
        "channel": r.channel.value if r.channel else None,
        "title": r.title, "hook": r.hook, "caption": r.caption,
        "hashtags": r.hashtags, "cta": r.cta, "status": r.status.value,
        "scheduled_at": r.scheduled_at, "published_at": r.published_at,
        "platform_post_id": r.platform_post_id, "learnings_used": r.learnings_used,
        "error": r.error, "retries": r.retries, "created_at": r.created_at,
    }
    if full:
        out["script"] = r.script
    return out
