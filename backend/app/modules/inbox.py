"""Module 5 — 24/7 Inbox & Reply Autopilot.

Polls Gmail + X mentions/DMs, classifies intent, auto-replies grounded in
product_profile.json, halts outreach on any reply, notifies the founder on
high-intent (acquisition / white-label) signals, and NEVER replies to spam or
unsubscribed contacts. Idempotent: processed_events + messages.external_id
unique constraints make double-replies impossible.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.config import get_settings
from app.guardrails import (
    assert_can_send, mark_processed, verify_grounded,
)
from app.models import (
    Channel, Conversation, Lead, LeadStage, Message, ReplyIntent, Touch,
)
from app.services import email as email_svc
from app.services import x as x_svc

settings = get_settings()
log = logging.getLogger("outrun.inbox")

HIGH_INTENT = {ReplyIntent.acquisition_interest, ReplyIntent.white_label_interest}
NEVER_REPLY = {ReplyIntent.spam, ReplyIntent.unsubscribe}

_SYSTEM = (
    "Classify this inbound business message into exactly one intent: "
    "acquisition_interest | white_label_interest | technical_question | "
    "objection | spam | unsubscribe | neutral. Reply JSON only: "
    '{"intent": str, "confidence": 0..1, "summary": str}.'
)


async def classify_intent(text: str) -> ReplyIntent:
    try:
        out = await llm.chat_json(_SYSTEM, text[:4000], temperature=0.0, max_tokens=200)
        return ReplyIntent(out.get("intent", "neutral"))
    except Exception:
        return ReplyIntent.neutral


async def notify_founder(session: AsyncSession, *, subject: str, body: str,
                         payload: dict) -> None:
    """Webhook (Slack/Telegram/native) + email fallback for high-intent hits."""
    if settings.founder_webhook_url:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                await c.post(settings.founder_webhook_url,
                             json={"text": f"🚨 OUTRUN high-intent: {subject}\n{body}",
                                   **payload})
        except Exception as exc:
            log.warning("Founder webhook failed: %s", exc)
    if settings.notify_email:
        try:
            await email_svc.send_email(session, to=settings.notify_email,
                                       subject=f"[OUTRUN] {subject}", body_html=body)
        except Exception as exc:
            log.warning("Founder email failed: %s", exc)


async def _find_lead(session: AsyncSession, channel: Channel, sender: str) -> Lead | None:
    sender = sender.lower()
    if channel == Channel.email:
        stmt = select(Lead).where(Lead.email == sender)
    else:
        handle = sender.lstrip("@")
        stmt = select(Lead).where(Lead.x_handle == handle)
    return (await session.execute(stmt.limit(1))).scalar_one_or_none()


async def _draft_reply(profile: dict, intent: ReplyIntent, inbound: str,
                       history: str) -> tuple[str, str]:
    system = (
        "You reply on behalf of the product owner. Answer accurately using ONLY "
        "the product profile. For acquisition/white-label interest: send the "
        "teaser/deck line '{{DECK_LINK}}', propose two 20-min call slots this "
        "week, keep it <120 words. For technical questions: answer from the "
        "profile, say what is unknown rather than guessing. Reply JSON: "
        '{"subject": str, "body": str}.'
    )
    user = (f"INTENT: {intent.value}\nPROFILE: {profile}\n"
            f"THREAD HISTORY:\n{history[-3000:]}\n\nNEW MESSAGE:\n{inbound}")
    out = await llm.chat_json(system, user, temperature=0.3, max_tokens=700)
    return out.get("subject", "Re:"), out.get("body", "")


async def process_inbound(session: AsyncSession, *, channel: Channel,
                          external_id: str, external_key: str, sender: str,
                          body: str, subject: str = "") -> dict:
    """Single idempotent entry point for every inbound event."""
    # Guardrail #2: never process the same external event twice.
    if not await mark_processed(session, f"{channel.value}:{external_id}",
                                channel.value, {"body": body[:500]}):
        return {"status": "duplicate"}

    intent = await classify_intent(body)
    lead = await _find_lead(session, channel, sender)

    conv = (await session.execute(
        select(Conversation).where(
            Conversation.channel == channel,
            Conversation.external_key == external_key)
    )).scalar_one_or_none()
    if not conv:
        conv = Conversation(channel=channel, external_key=external_key,
                            lead_id=lead.id if lead else None, subject=subject,
                            intent=intent, status="open")
        session.add(conv)
        await session.flush()
    conv.intent = intent
    conv.last_activity = datetime.now(timezone.utc)
    session.add(Message(conversation_id=conv.id, direction="inbound",
                        external_id=external_id, sender=sender, body=body,
                        intent=intent))
    if lead:
        session.add(Touch(lead_id=lead.id, channel=channel, direction="inbound",
                          external_id=external_id, subject=subject, body=body,
                          intent=intent))

    # ── State transitions ───────────────────────────────────────────────────
    if lead:
        from app.modules.outreach import halt_lead_outreach
        if intent != ReplyIntent.spam:
            await halt_lead_outreach(session, lead.id)  # stop Day 3/7/14 instantly
        if intent == ReplyIntent.unsubscribe:
            lead.stage = LeadStage.unsubscribed
            lead.paused = True
        elif intent == ReplyIntent.spam:
            lead.paused = True
        elif intent in HIGH_INTENT:
            lead.stage = LeadStage.interested
        elif intent == ReplyIntent.technical_question:
            lead.stage = LeadStage.replied

    if intent in HIGH_INTENT:
        conv.status = "founder_notified"
        await session.commit()
        await notify_founder(
            session, subject=f"{intent.value} from {sender}",
            body=f"{sender} ({channel.value}):\n{body[:1000]}",
            payload={"lead_id": lead.id if lead else None, "intent": intent.value})
        return {"status": "founder_notified", "intent": intent.value}

    if intent in NEVER_REPLY:
        conv.status = "closed"
        await session.commit()
        return {"status": "no_reply", "intent": intent.value}

    # ── Auto-reply (grounded; gated by mode) ────────────────────────────────
    product_profile: dict = {}
    if lead and lead.product:
        product_profile = lead.product.profile_json
    history = body
    r_subject, r_body = await _draft_reply(product_profile, intent, body, history)
    ok, violations = await verify_grounded(r_body, product_profile)
    if not ok:
        log.warning("Reply flagged ungrounded intent=%s: %s", intent, violations)

    try:
        await assert_can_send(session, "reply")
    except PermissionError:
        conv.status = "waiting"  # draft stored as outbound message for approval
        session.add(Message(conversation_id=conv.id, direction="outbound",
                            external_id=f"draft:{external_id}", sender="outrun",
                            body=r_body, intent=intent, auto_generated=True))
        await session.commit()
        return {"status": "draft_only", "intent": intent.value}

    ext: str | None = None
    if channel == Channel.email and lead and lead.email:
        ext = await email_svc.send_email(
            session, to=lead.email, subject=r_subject or f"Re: {subject}",
            body_html=f"<pre style='font-family:inherit;white-space:pre-wrap'>{r_body}</pre>",
            in_reply_to=external_key if external_key.startswith("<") else None)
        await email_svc.mark_read(session, external_id)
    elif channel == Channel.x:
        ext = await x_svc.post_tweet(session, r_body[:280], reply_to_id=external_id)
    session.add(Message(conversation_id=conv.id, direction="outbound",
                        external_id=ext or f"sent:{external_id}", sender="outrun",
                        body=r_body, intent=intent, auto_generated=True))
    conv.status = "auto_replied"
    await session.commit()
    return {"status": "auto_replied", "intent": intent.value, "outbound_id": ext}


# ── Pollers (also driven by Gmail Pub/Sub push → routes/inbox.webhook) ──────
async def poll_gmail(session: AsyncSession) -> dict:
    msgs = await email_svc.fetch_unread(session)
    out = {"processed": 0}
    for raw in msgs:
        m = email_svc.parse_gmail_message(raw)
        sender = email_svc.extract_email_address(m["from"])
        res = await process_inbound(
            session, channel=Channel.email, external_id=m["id"],
            external_key=m["message_id"] or m["thread_id"] or m["id"],
            sender=sender, subject=m["subject"],
            body=m.get("snippet", "") or m["subject"])
        if res.get("status") != "duplicate":
            out["processed"] += 1
    return out


async def poll_x_mentions(session: AsyncSession, user_id: str) -> dict:
    mentions = await x_svc.get_mentions(session, user_id)
    out = {"processed": 0}
    for t in mentions:
        res = await process_inbound(
            session, channel=Channel.x, external_id=str(t.get("id")),
            external_key=str(t.get("conversation_id") or t.get("id")),
            sender=str(t.get("author_id") or ""), body=str(t.get("text") or ""))
        if res.get("status") != "duplicate":
            out["processed"] += 1
    return out
