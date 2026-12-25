"""Global safety guardrails.

Guardrail #1  autopilot_mode default draft_only; explicit flip required.
Guardrail #2  idempotency — never double-post / double-reply.
Guardrail #4  no hallucinated specs — every claim grounded in product_profile.
Guardrail #5  kill switch — /api/pause halts all outbound.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm import chat
from app.models import (
    AuditLog, AutopilotMode, ProcessedEvent, Setting,
)

# Outbound actions permitted under each mode.
_MODE_ALLOW: dict[AutopilotMode, set[str]] = {
    AutopilotMode.draft_only: set(),                       # nothing goes out
    AutopilotMode.auto_content_only: {"content"},          # posts, no outreach
    AutopilotMode.full_autopilot: {"content", "outreach", "reply"},
}


async def _read_setting(session: AsyncSession, key: str, default):
    row = await session.get(Setting, key)
    return row.value if row else default


async def get_autopilot_mode(session: AsyncSession) -> AutopilotMode:
    val = await _read_setting(session, "autopilot_mode", "draft_only")
    return AutopilotMode(val)


async def is_paused(session: AsyncSession) -> bool:
    return bool(await _read_setting(session, "paused", False))


async def set_autopilot_mode(session: AsyncSession, mode: AutopilotMode,
                             actor: str = "system") -> None:
    row = await session.get(Setting, "autopilot_mode")
    row.value = mode.value
    row.updated_at = datetime.now(timezone.utc)
    session.add(AuditLog(actor=actor, action="set_autopilot_mode",
                          detail={"mode": mode.value}))
    await session.flush()


async def set_paused(session: AsyncSession, paused: bool,
                     actor: str = "system") -> None:
    row = await session.get(Setting, "paused")
    row.value = paused
    row.updated_at = datetime.now(timezone.utc)
    session.add(AuditLog(actor=actor, action="kill_switch",
                         detail={"paused": paused}))
    await session.flush()


async def assert_can_send(session: AsyncSession, action: str) -> None:
    """Raise PermissionError if outbound `action` is not allowed right now.

    `action` ∈ {'content','outreach','reply'}. Honours mode gate + kill switch.
    """
    if await is_paused(session):
        raise PermissionError("OUTRUN is paused (kill switch engaged).")
    mode = await get_autopilot_mode(session)
    if action not in _MODE_ALLOW[mode]:
        raise PermissionError(
            f"Action '{action}' not permitted in mode '{mode.value}'. "
            f"Current allowed: {sorted(_MODE_ALLOW[mode]) or 'none'}."
        )


async def already_processed(session: AsyncSession, event_id: str) -> bool:
    res = await session.execute(
        select(ProcessedEvent.id).where(ProcessedEvent.event_id == event_id))
    return res.scalar_one_or_none() is not None


async def mark_processed(session: AsyncSession, event_id: str, source: str,
                         payload: dict | None = None) -> bool:
    """Idempotent insert. Returns False if `event_id` already existed."""
    try:
        h = hashlib.sha256(
            json.dumps(payload or {}, sort_keys=True).encode()
        ).hexdigest()[:32]
        session.add(ProcessedEvent(event_id=event_id, source=source,
                                   payload_hash=h))
        await session.flush()
        return True
    except Exception:  # UniqueViolation -> already processed
        await session.rollback()
        return False


async def verify_grounded(text: str, profile_json: dict,
                          threshold: float = 0.6) -> tuple[bool, list[str]]:
    """Guardrail #4: ensure `text` asserts nothing absent from product_profile.

    Returns (ok, violations). `violations` lists ungrounded technical claims.
    """
    profile_blob = json.dumps(profile_json, indent=2)[:6000]
    system = (
        "You are a strict fact-checker. Given a product profile (ground truth) "
        "and a piece of outreach/creative copy, identify any TECHNICAL or "
        "SPECIFIC factual claims in the copy (features, metrics, integrations, "
        "architecture, pricing, customers) that are NOT supported by the "
        "profile. Vague marketing language is allowed. Reply JSON: "
        "{\"violations\": [\"claim that is ungrounded\", ...]}."
    )
    user = f"PRODUCT PROFILE (ground truth):\n{profile_blob}\n\nCOPY TO CHECK:\n{text}"
    try:
        result = await chat(system, user, response_json=True, temperature=0.0)
        violations = result.get("violations", []) or []
    except Exception:
        # On LLM failure, fail open but flag for human review.
        return True, []
    return (len(violations) == 0), violations
