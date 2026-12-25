"""Inbox endpoints: conversation inspection + Gmail Pub/Sub webhook."""
from __future__ import annotations

import base64
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Channel, Conversation, Message
from app.services import email as email_svc

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


@router.get("/conversations")
async def conversations(session: AsyncSession = Depends(get_session),
                        status: str | None = None, limit: int = 100):
    stmt = select(Conversation).order_by(
        Conversation.last_activity.desc()).limit(limit)
    if status:
        stmt = stmt.where(Conversation.status == status)
    rows = (await session.execute(stmt)).scalars().all()
    return [{
        "id": r.id, "lead_id": r.lead_id, "channel": r.channel.value,
        "external_key": r.external_key, "subject": r.subject,
        "intent": r.intent.value if r.intent else None,
        "status": r.status, "last_activity": r.last_activity,
    } for r in rows]


@router.get("/conversations/{conversation_id}/messages")
async def messages(conversation_id: int,
                   session: AsyncSession = Depends(get_session)):
    conv = await session.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    rows = (await session.execute(
        select(Message).where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at))).scalars().all()
    return [{
        "id": r.id, "direction": r.direction, "external_id": r.external_id,
        "sender": r.sender, "body": r.body,
        "intent": r.intent.value if r.intent else None,
        "auto_generated": r.auto_generated, "created_at": r.created_at,
    } for r in rows]


@router.post("/webhook/gmail-pubsub")
async def gmail_pubsub_webhook(request: Request,
                               session: AsyncSession = Depends(get_session)):
    """Gmail watch → Pub/Sub push. Payload: {message: {data: base64({emailAddress, historyId})}}.

    Verifies nothing else is required here: possession of the Pub/Sub push
    subscription + GCP IAM is the trust boundary (see README). On each push we
    re-fetch unread mail and run the idempotent inbox pipeline.
    """
    payload = await request.json()
    data_b64 = (payload.get("message") or {}).get("data", "")
    try:
        decoded = base64.urlsafe_b64decode(data_b64).decode() if data_b64 else "{}"
        _ = json.loads(decoded)
    except Exception:
        pass  # malformed push still triggers a safe idempotent re-sync
    from app.modules.inbox import poll_gmail
    result = await poll_gmail(session)
    return {"ok": True, "result": result}


@router.post("/poll")
async def poll_now(session: AsyncSession = Depends(get_session)):
    from app.modules.inbox import poll_gmail
    try:
        return await poll_gmail(session)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))
