"""Seed a demo product profile + sample leads (no live sends, draft_only).

Usage:  python -m scripts.seed_demo        (from backend/, DATABASE_URL set)
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.db import session_scope
from app.models import Lead, OutreachTrack, Product

DEMO_PROFILE = {
    "one_line_pitch": "Demo SaaS that turns support tickets into product roadmaps",
    "technical_differentiators": ["Ticket clustering with pgvector", "Slack-native digests"],
    "technical_moat": "Proprietary ticket→feature taxonomy trained on labelled data",
    "ideal_customer_profile": {
        "primary": "B2B SaaS companies 50–500 employees",
        "titles": ["VP Engineering", "Head of Product", "Head of Corp Dev"],
    },
    "visual_narrative_theme": {
        "color_palette": {"primary": "#5EEAD4", "accent": "#F59E0B",
                          "background": "#0B0F19", "text": "#FFFFFF"},
        "typography": {"heading": "Inter", "body": "Inter"},
        "tone_of_voice": "Direct, builder-first, no hype",
        "hook_templates": ["We fed 10,000 tickets into this…"],
        "content_pillars": ["Live demo", "Founder build log"],
    },
    "gtm_deal_strategy": {
        "tier_1_organic_viral": "Demo-led Shorts/Reels",
        "tier_2_developer_community": "DevRel posts + OSS sample",
        "tier_3_enterprise_acquisition_white_label": "Corp-dev outreach",
        "acquisition_pitch": "Acquire the clustered-ticket IP + team",
        "white_label_pitch": "License the insight engine under your brand",
    },
}

LEADS = [
    ("Acme Cloud", "Priya Nair", "priya@acme.example", "VP Engineering", 0.92),
    ("Northwind SaaS", "Tom Becker", "tom@northwind.example", "Head of Corp Dev", 0.87),
    ("Globex", None, None, "Head of Product", 0.74),
]


async def main() -> None:
    async with session_scope() as s:
        existing = (await s.execute(
            select(Product).where(Product.name == "Demo SaaS"))).scalar_one_or_none()
        if existing:
            product = existing
        else:
            product = Product(name="Demo SaaS", status="ready",
                              one_line_pitch=DEMO_PROFILE["one_line_pitch"],
                              profile_json=DEMO_PROFILE)
            s.add(product)
            await s.flush()
        for company, name, email, role, score in LEADS:
            s.add(Lead(company=company, contact_name=name, email=email, role=role,
                       product_id=product.id, track=OutreachTrack.both,
                       score=score, fit_reason="demo seed lead", source="seed"))
        await s.commit()
    print(f"Seeded product #{product.id} + {len(LEADS)} leads (draft_only).")


if __name__ == "__main__":
    asyncio.run(main())
