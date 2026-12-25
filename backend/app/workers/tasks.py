"""Celery task definitions — thin sync wrappers over the async modules."""
from __future__ import annotations

import asyncio
import logging
import os

from celery import shared_task

from app.db import session_scope
from app.workers.celery_app import celery_app

log = logging.getLogger("outrun.tasks")


def _run(coro):
    return asyncio.run(coro)


async def _with_session(fn, *args, **kwargs):
    async with session_scope() as session:
        return await fn(session, *args, **kwargs)


@shared_task(name="app.workers.tasks.analyze_product", bind=True, max_retries=2)
def analyze_product_task(self, product_id: int):
    from app.modules.analyzer import analyze_product
    try:
        return _run(_with_session(analyze_product, product_id))
    except Exception as exc:  # retry transient crawl/LLM failures
        raise self.retry(exc=exc, countdown=30) from exc


@shared_task(name="app.workers.tasks.send_due_outreach")
def send_due_outreach():
    from app.modules.outreach import send_due
    return _run(_with_session(send_due))


@shared_task(name="app.workers.tasks.poll_inbox_all")
def poll_inbox_all():
    from app.modules import inbox
    async def _all(session):
        results = {}
        try:
            results["gmail"] = await inbox.poll_gmail(session)
        except Exception as exc:
            results["gmail_error"] = str(exc)
        x_user = os.environ.get("X_USER_ID", "")
        if x_user:
            try:
                results["x"] = await inbox.poll_x_mentions(session, x_user)
            except Exception as exc:
                results["x_error"] = str(exc)
        return results
    return _run(_with_session(_all))


@shared_task(name="app.workers.tasks.pull_due_retention")
def pull_due_retention():
    from app.modules.analytics import pull_due
    return _run(_with_session(pull_due))


@shared_task(name="app.workers.tasks.publish_due_content")
def publish_due_content():
    from app.modules.content import publish_due
    public_url = os.environ.get("PUBLIC_MEDIA_BASE_URL", "") or None
    async def _pub(session):
        return await publish_due(session, public_video_url=public_url)
    return _run(_with_session(_pub))


@shared_task(name="app.workers.tasks.render_and_publish_content")
def render_and_publish_content(calendar_id: int):
    """End-to-end: script already exists → render 9:16 → publish (mode-gated)."""
    from app.modules.content import publish_content, render_vertical_video
    async def _pipeline(session):
        await render_vertical_video(session, calendar_id)
        public_url = os.environ.get("PUBLIC_MEDIA_BASE_URL", "") or None
        try:
            post_id = await publish_content(session, calendar_id,
                                            public_video_url=public_url)
            return {"calendar_id": calendar_id, "platform_post_id": post_id}
        except PermissionError as exc:
            return {"calendar_id": calendar_id, "published": False, "reason": str(exc)}
    return _run(_with_session(_pipeline))
