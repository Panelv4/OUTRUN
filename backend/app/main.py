"""OUTRUN FastAPI application entrypoint.

Run: uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes import analytics, content, inbox, leads, oauth, product, settings as settings_routes

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
settings = get_settings()

app = FastAPI(
    title="OUTRUN",
    description="24/7 autonomous Growth, Content, and M&A/White-Label Outreach.",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_base_url, "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (product.router, leads.router, content.router, analytics.router,
          inbox.router, settings_routes.router, oauth.router):
    app.include_router(r)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "outrun-api", "env": settings.env}


@app.get("/")
async def root():
    return {"service": "OUTRUN", "docs": "/docs", "health": "/health",
            "warning": "Starts in draft_only mode. Flip autopilot in the dashboard."}
