"""Celery app + Celery Beat schedule (24/7 state-machine driver).

Containers: `worker` (executes tasks) and `scheduler` (beat emits them).
Every task wraps an async module function with asyncio.run(); each task is
safe to re-run after a crash because all mutations are idempotent in Postgres.
"""
from __future__ import annotations

import asyncio
import logging

from celery import Celery

from app.config import get_settings
from app.db import session_scope

settings = get_settings()
log = logging.getLogger("outrun.worker")

celery_app = Celery(
    "outrun",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,                 # re-deliver on worker crash
    worker_prefetch_multiplier=1,
    beat_schedule={
        # 24/7 inbox autopilot — poll Gmail/X for replies & high-intent signals
        "poll-inbox": {
            "task": "app.workers.tasks.poll_inbox_all",
            "schedule": float(settings.gmail_poll_interval_s),
        },
        # follow-up engine: Day 3 / 7 / 14 sends (auto-halts on reply)
        "send-due-outreach": {
            "task": "app.workers.tasks.send_due_outreach",
            "schedule": 300.0,
        },
        # publish scheduled content whose time has come
        "publish-due-content": {
            "task": "app.workers.tasks.publish_due_content",
            "schedule": 300.0,
        },
        # retention feedback loop: snapshots at 24h/72h/7d per video
        "pull-retention": {
            "task": "app.workers.tasks.pull_due_retention",
            "schedule": 3600.0,
        },
    },
)


def run_async(coro_factory):
    """Run an async function that takes a session: `async def f(session)`."""
    async def _runner(*args, **kwargs):
        async with session_scope() as session:
            return await coro_factory(session, *args, **kwargs)
    return asyncio.run(_runner())
