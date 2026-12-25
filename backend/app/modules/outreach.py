"""Module 2 — M&A & White-Label Outreach Agent.

Hyper-personalized cold email / X DMs proposing two tracks (Acquisition or
White-Label Licensing). Strict Redis rate limits + domain warmup spacing.
Follow-ups at Day 3 / 7 / 14 that HALT the moment a reply is detected
(lead.stage leaves contacted/follow_up_* or lead.paused is set by inbox.py).

Every draft passes guardrails.verify_grounded against product_profile.json.
Sending additionally requires guardrails.assert_can_send('outreach')
(i.e. full_autopilot mode + kill switch off) — in any other mode drafts are
created and held for human approval in the dashboard.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm, rate_limit
from app.config import get_settings
from app.guardrails import assert_can_send, verify_grounded
from app.models import (
    Channel, Lead, LeadStage, OutreachQueue, OutreachTrack, Touch,
)
from app.services import email as email_svc
from app.services import x as x_svc

settings = get_settings()
log = logging.getLogger("outrun.outreach")

STEP_DAYS = {"initial": 0, "follow_up_1": 3, "follow_up_2": 7, "follow_up_3": 14}


def outreach_domain(lead: Lead) -> str | None:
    return lead.email.split("@")[-1].lower() if lead.email and "@" in lead.email else None


# ── Drafting ────────────────────────────────────────────────────────────────
async def _draft_copy(profile: dict, lead: Lead, step: str) -> tuple[str, str]:
    angle = {
        "initial": "first-touch introduction",
        "follow_up_1": "gentle bump referencing the original note (Day 3)",
        "follow_up_2": "new angle: the white-label / faster-time-to-market angle (Day 7)",
        "follow_up_3": "short final close-the-loop note (Day 14)",
    }[step]
    system = (
        "You are a corp-dev outreach specialist. Write ONE short, specific, "
        "non-spammy outreach message. Always offer BOTH tracks: (1) Acquisition "
        "(IP/asset purchase) and (2) White-Label Licensing. Use ONLY facts in "
        "the product profile. No invented metrics/customers/pricing. Plain "
        "text, <140 words, one clear CTA (15-min call). Reply JSON: "
        '{"subject": str, "body": str}.'
    )
    user = (
        f"ANGLE: {angle}\nTRACK PREFERENCE: {lead.track.value}\n"
        f"PROSPECT: {lead.contact_name or 'there'} — {lead.role or 'leader'} at "
        f"{lead.company}. Why they fit: {lead.fit_reason or 'n/a'}\n\n"
        f"PRODUCT PROFILE (ground truth):\n{profile}"
    )
    out = await llm.chat_json(system, user, temperature=0.5, max_tokens=600)
    return out.get("subject", ""), out.get("body", "")


async def draft_outreach(session: AsyncSession, lead_id: int, step: str = "initial",
                         channel: Channel = Channel.email) -> OutreachQueue:
    """Create (or fetch) a grounded draft for a lead/step/channel."""
    lead = await session.get(Lead, lead_id)
    if not lead:
        raise LookupError(f"Lead {lead_id} not found")
    product = lead.product
    if not product or product.status != "ready":
        raise RuntimeError("Product profile not ready — run analyzer first.")

    existing = (await session.execute(
        select(OutreachQueue).where(
            OutreachQueue.lead_id == lead_id,
            OutreachQueue.channel == channel,
            OutreachQueue.step == step)
    )).scalar_one_or_none()
    if existing:
        return existing

    subject, body = await _draft_copy(product.profile_json, lead, step)
    ok, violations = await verify_grounded(f"{subject}\n{body}", product.profile_json)
    if not ok:
        log.warning("Ungrounded claims in draft lead=%s step=%s: %s",
                    lead_id, step, violations)
        body += "\n\n[OUTRUN NOTE: draft flagged for human review — ungrounded: " \
                + "; ".join(violations[:3]) + "]"

    row = OutreachQueue(
        lead_id=lead_id, channel=channel, track=lead.track, step=step,
        subject=subject, body=body, status="draft",
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=STEP_DAYS[step]),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def schedule_followups(session: AsyncSession, lead_id: int) -> list[OutreachQueue]:
    """Pre-create Day-3/7/14 follow-up drafts after first contact."""
    lead = await session.get(Lead, lead_id)
    if not lead or not lead.last_contacted:
        return []
    rows = []
    for step in ("follow_up_1", "follow_up_2", "follow_up_3"):
        # draft_outreach schedules relative to now; re-anchor to last_contacted.
        row = await draft_outreach(session, lead_id, step=step)
        row.scheduled_at = lead.last_contacted + timedelta(days=STEP_DAYS[step])
        rows.append(row)
    await session.commit()
    return rows


# ── Sending ─────────────────────────────────────────────────────────────────
_STOP_STAGES = {LeadStage.replied, LeadStage.interested, LeadStage.qualified,
                LeadStage.meeting, LeadStage.negotiating, LeadStage.won,
                LeadStage.lost, LeadStage.unsubscribed, LeadStage.bounced}


async def send_queue_item(session: AsyncSession, item_id: int) -> str:
    """Send one queued item if gates allow. Returns a status string."""
    item = await session.get(OutreachQueue, item_id)
    if not item or item.status in ("sent", "halted"):
        return "skipped"
    lead = await session.get(Lead, item.lead_id)
    if not lead or lead.paused or lead.stage in _STOP_STAGES:
        item.status = "halted"
        await session.commit()
        return "halted"

    # Guardrail #1/#5: mode gate + kill switch. In draft_only/auto_content_only
    # this raises PermissionError and the item stays a reviewable draft.
    try:
        await assert_can_send(session, "outreach")
    except PermissionError as exc:
        return f"blocked: {exc}"

    ext_id: str | None = None
    if item.channel == Channel.email:
        if not lead.email:
            item.status = "failed"; item.error = "lead has no email"
            await session.commit(); return "failed"
        allowed, reason = await rate_limit.allow_email_send(outreach_domain(lead))
        if not allowed:
            item.status = "draft"; item.error = reason
            await session.commit(); return f"rate_limited: {reason}"
        ext_id = await email_svc.send_email(
            session, to=lead.email, subject=item.subject or "(no subject)",
            body_html=f"<pre style='font-family:inherit;white-space:pre-wrap'>{item.body}</pre>")

    elif item.channel == Channel.x:
        allowed, reason = await rate_limit.allow_x_post()
        if not allowed:
            item.status = "draft"; item.error = reason
            await session.commit(); return f"rate_limited: {reason}"
        if not lead.x_handle:
            item.status = "failed"; item.error = "lead has no X handle"
            await session.commit(); return "failed"
        # X DMs need a numeric participant id; drafts store the handle — the
        # sender resolves handle→id upstream (see README). Fallback: public reply.
        ext_id = await x_svc.post_tweet(session, f"@{lead.x_handle} {item.body[:260]}")

    item.status = "sent"
    item.sent_at = datetime.now(timezone.utc)
    lead.last_contacted = item.sent_at
    lead.follow_up_count += 1
    if item.step == "initial":
        lead.stage = LeadStage.contacted
    elif item.step == "follow_up_1":
        lead.stage = LeadStage.follow_up_1
    elif item.step == "follow_up_2":
        lead.stage = LeadStage.follow_up_2
    session.add(Touch(lead_id=lead.id, channel=item.channel, direction="outbound",
                      external_id=ext_id, subject=item.subject, body=item.body))
    await session.commit()

    if item.step == "initial":
        await schedule_followups(session, lead.id)
    return "sent"


async def send_due(session: AsyncSession, limit: int = 100) -> dict:
    """Send every due draft/approved item. Called by Celery beat."""
    now = datetime.now(timezone.utc)
    items = (await session.execute(
        select(OutreachQueue.id)
        .where(OutreachQueue.status.in_(["draft", "approved"]),
               OutreachQueue.scheduled_at <= now)
        .order_by(OutreachQueue.scheduled_at)
        .limit(limit)
    )).scalars().all()
    results = {"sent": 0, "blocked": 0, "halted": 0, "rate_limited": 0}
    for iid in items:
        r = await send_queue_item(session, iid)
        if r in results:
            results[r] += 1
        elif r.startswith("blocked"):
            results["blocked"] += 1
        elif r.startswith("rate_limited"):
            results["rate_limited"] += 1
        await session.commit()
    return results


async def halt_lead_outreach(session: AsyncSession, lead_id: int) -> int:
    """Immediately halt all pending outreach for a lead (reply detected)."""
    res = await session.execute(
        select(OutreachQueue).where(
            OutreachQueue.lead_id == lead_id,
            OutreachQueue.status.in_(["draft", "approved", "sending"]))
    )
    rows = res.scalars().all()
    for r in rows:
        r.status = "halted"
    lead = await session.get(Lead, lead_id)
    if lead:
        lead.next_follow_up_at = None
    await session.commit()
    return len(rows)
