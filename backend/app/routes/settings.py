"""Settings + mode gate + kill switch (guardrails #1 and #5)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app import guardrails
from app.config import get_settings
from app.db import get_session
from app.models import AuditLog, AutopilotMode, Setting

router = APIRouter(prefix="/api", tags=["settings"])
settings = get_settings()


class ModeUpdate(BaseModel):
    autopilot_mode: AutopilotMode


@router.get("/settings")
async def get_all_settings(session: AsyncSession = Depends(get_session)):
    mode = await guardrails.get_autopilot_mode(session)
    paused = await guardrails.is_paused(session)
    return {
        "autopilot_mode": mode.value,
        "paused": paused,
        "rate_limits": {
            "email_per_hour": settings.email_per_hour,
            "email_per_domain_per_day": settings.email_per_domain_per_day,
            "x_posts_per_day": settings.x_posts_per_day,
            "domain_warmup_days": settings.domain_warmup_days,
        },
        "follow_up_days": settings.follow_up_days_list,
        "retention_pull_hours": settings.retention_pull_hours_list,
        "modes": [m.value for m in AutopilotMode],
        "mode_permissions": {
            "draft_only": [],
            "auto_content_only": ["content"],
            "full_autopilot": ["content", "outreach", "reply"],
        },
    }


@router.put("/settings/mode")
async def update_mode(payload: ModeUpdate,
                      session: AsyncSession = Depends(get_session)):
    await guardrails.set_autopilot_mode(session, payload.autopilot_mode,
                                        actor="dashboard")
    await session.commit()
    return {"autopilot_mode": payload.autopilot_mode.value}


@router.post("/pause")
async def pause(session: AsyncSession = Depends(get_session)):
    """KILL SWITCH — halts all outbound sending & publishing immediately."""
    await guardrails.set_paused(session, True, actor="dashboard:kill_switch")
    await session.commit()
    return {"paused": True}


@router.post("/resume")
async def resume(session: AsyncSession = Depends(get_session)):
    await guardrails.set_paused(session, False, actor="dashboard")
    await session.commit()
    return {"paused": False}


@router.get("/audit")
async def audit(session: AsyncSession = Depends(get_session), limit: int = 50):
    from sqlalchemy import select
    rows = (await session.execute(
        select(AuditLog).order_by(AuditLog.id.desc()).limit(limit))).scalars().all()
    return [{"id": r.id, "actor": r.actor, "action": r.action,
             "detail": r.detail, "created_at": r.created_at} for r in rows]
