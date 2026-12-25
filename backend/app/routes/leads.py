"""Lead CRM endpoints + outreach drafting/sending."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Channel, Lead, LeadStage, OutreachTrack

router = APIRouter(prefix="/api/leads", tags=["leads"])


class LeadCreate(BaseModel):
    company: str
    product_id: int | None = None
    contact_name: str | None = None
    email: str | None = None
    x_handle: str | None = None
    role: str | None = None
    fit_reason: str | None = None
    track: OutreachTrack = OutreachTrack.both
    score: float = 0.0
    source: str | None = None


@router.post("", status_code=201)
async def create_lead(payload: LeadCreate,
                      session: AsyncSession = Depends(get_session)):
    row = Lead(**payload.model_dump())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _serialize(row)


@router.post("/import-csv")
async def import_csv(file: UploadFile, product_id: int | None = None,
                     session: AsyncSession = Depends(get_session)):
    """CSV columns: company,contact_name,email,x_handle,role,fit_reason,score"""
    raw = (await file.read()).decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(raw))
    created, skipped = 0, 0
    for r in reader:
        if not (r.get("company") or "").strip():
            skipped += 1
            continue
        row = Lead(
            company=r["company"].strip(), product_id=product_id,
            contact_name=(r.get("contact_name") or "").strip() or None,
            email=(r.get("email") or "").strip().lower() or None,
            x_handle=(r.get("x_handle") or "").strip().lstrip("@") or None,
            role=(r.get("role") or "").strip() or None,
            fit_reason=(r.get("fit_reason") or "").strip() or None,
            score=float(r.get("score") or 0), source="csv-import")
        session.add(row)
        created += 1
    await session.commit()
    return {"created": created, "skipped": skipped}


@router.get("")
async def list_leads(session: AsyncSession = Depends(get_session),
                     stage: LeadStage | None = None, product_id: int | None = None,
                     limit: int = 200):
    stmt = select(Lead).order_by(Lead.score.desc(), Lead.id.desc()).limit(limit)
    if stage:
        stmt = stmt.where(Lead.stage == stage)
    if product_id:
        stmt = stmt.where(Lead.product_id == product_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize(r) for r in rows]


@router.get("/{lead_id}")
async def get_lead(lead_id: int, session: AsyncSession = Depends(get_session)):
    row = await session.get(Lead, lead_id)
    if not row:
        raise HTTPException(404, "Lead not found")
    return _serialize(row)


@router.patch("/{lead_id}/stage")
async def update_stage(lead_id: int, payload: dict,
                       session: AsyncSession = Depends(get_session)):
    row = await session.get(Lead, lead_id)
    if not row:
        raise HTTPException(404, "Lead not found")
    try:
        row.stage = LeadStage(payload["stage"])
    except (KeyError, ValueError):
        raise HTTPException(422, f"Invalid stage. {payload.get('stage')}")
    if "paused" in payload:
        row.paused = bool(payload["paused"])
    await session.commit()
    return _serialize(row)


@router.post("/{lead_id}/draft")
async def draft(lead_id: int, step: str = "initial",
                channel: Channel = Channel.email,
                session: AsyncSession = Depends(get_session)):
    from app.modules.outreach import draft_outreach
    try:
        row = await draft_outreach(session, lead_id, step=step, channel=channel)
    except (LookupError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))
    return {"id": row.id, "lead_id": row.lead_id, "channel": row.channel.value,
            "step": row.step, "subject": row.subject, "body": row.body,
            "status": row.status, "scheduled_at": row.scheduled_at}


@router.post("/{lead_id}/send")
async def send_now(lead_id: int, queue_id: int,
                   session: AsyncSession = Depends(get_session)):
    from app.modules.outreach import send_queue_item
    result = await send_queue_item(session, queue_id)
    return {"queue_id": queue_id, "lead_id": lead_id, "result": result}


def _serialize(r: Lead) -> dict:
    return {
        "id": r.id, "product_id": r.product_id, "company": r.company,
        "contact_name": r.contact_name, "email": r.email,
        "x_handle": r.x_handle, "role": r.role, "fit_reason": r.fit_reason,
        "track": r.track.value if r.track else None,
        "stage": r.stage.value if r.stage else None,
        "score": r.score, "source": r.source, "paused": r.paused,
        "follow_up_count": r.follow_up_count,
        "last_contacted": r.last_contacted,
        "next_follow_up_at": r.next_follow_up_at,
        "created_at": r.created_at,
    }
