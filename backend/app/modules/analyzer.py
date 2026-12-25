"""Module 1 — Product Analyzer & Strategy Engine.

Input: GitHub repo URL, live website URL, or uploaded docs.
Crawls the source, extracts architecture / moat / ICP / pain points, asks the
LLM for a structured profile, and stores it as `product_profile.json`
(products.profile_json) plus a pgvector embedding for grounding retrievals.

Everything downstream (outreach, content, inbox replies) MUST ground claims in
this profile — see guardrails.verify_grounded.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.models import Product

log = logging.getLogger("outrun.analyzer")

_MAX_CHARS = 24_000  # crawl budget fed to the LLM
_SYSTEM = (
    "You are a Staff Product Strategist + M&A analyst. From the supplied product "
    "material, produce ONLY JSON matching this schema (no markdown):\n"
    "{\n"
    '  "one_line_pitch": str,\n'
    '  "category": str,\n'
    '  "target_buyers": [str],\n'
    '  "pain_points": [str],\n'
    '  "technical_differentiators": [str],\n'
    '  "technical_moat": str,\n'
    '  "architecture_summary": str,\n'
    '  "ideal_customer_profile": {"primary": str, "secondary": str, "company_size": str, "titles": [str], "budget_signal": str},\n'
    '  "visual_narrative_theme": {"color_palette": {"primary": "#hex", "accent": "#hex", "background": "#hex", "text": "#hex"}, "typography": {"heading": str, "body": str}, "tone_of_voice": str, "hook_templates": [str], "content_pillars": [str]},\n'
    '  "gtm_deal_strategy": {"tier_1_organic_viral": str, "tier_2_developer_community": str, "tier_3_enterprise_acquisition_white_label": str, "acquisition_pitch": str, "white_label_pitch": str},\n'
    '  "existing_demos": [str],\n'
    '  "evidence": [str]  // verbatim snippets from the source justifying claims\n'
    "}\n"
    "Rules: never invent metrics, customers, integrations or pricing not present "
    "in the source. If unknown, say 'not specified in source material'."
)


# ── Crawlers ────────────────────────────────────────────────────────────────
def _strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


async def crawl_url(url: str) -> str:
    """Fetch a live URL (or raw README/docs URL) and return plain text."""
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        r = await c.get(url, headers={"User-Agent": "OUTRUN-Analyzer/0.1"})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        return _strip_html(r.text) if "html" in ctype else r.text


async def crawl_github(repo_url: str) -> str:
    """Crawl a GitHub repo via the REST API: README + top-level tree + manifests."""
    m = re.search(r"github\.com/([^/]+)/([^/]+?)(?:\.git)?(?:/|$)", repo_url)
    if not m:
        raise ValueError(f"Not a GitHub repo URL: {repo_url}")
    owner, repo = m.group(1), m.group(2)
    api = f"https://api.github.com/repos/{owner}/{repo}"
    chunks: list[str] = []
    async with httpx.AsyncClient(timeout=30, headers={
        "User-Agent": "OUTRUN-Analyzer/0.1", "Accept": "application/vnd.github+json",
    }) as c:
        # README (raw)
        readme = await c.get(f"{api}/readme", headers={"Accept": "application/vnd.github.raw"})
        if readme.status_code == 200:
            chunks.append("# README\n" + readme.text[:8000])
        # repo metadata
        meta = await c.get(api)
        if meta.status_code == 200:
            d = meta.json()
            chunks.append(
                f"# Repo meta\ndescription: {d.get('description')}\n"
                f"topics: {', '.join(d.get('topics') or [])}\n"
                f"language: {d.get('language')} stars: {d.get('stargazers_count')}"
            )
        # file tree (shallow) + key manifests
        tree = await c.get(f"{api}/git/trees/HEAD?recursive=1")
        if tree.status_code == 200:
            paths = [t["path"] for t in tree.json().get("tree", [])][:400]
            chunks.append("# File tree\n" + "\n".join(paths))
        for name in ("package.json", "pyproject.toml", "requirements.txt",
                     "Cargo.toml", "go.mod", "docker-compose.yml"):
            f = await c.get(f"{api}/contents/{name}",
                            headers={"Accept": "application/vnd.github.raw"})
            if f.status_code == 200:
                chunks.append(f"# {name}\n" + f.text[:3000])
    return "\n\n".join(chunks)[:_MAX_CHARS]


def crawl_docs_path(path: str) -> str:
    """Read uploaded spec/docs (txt/md/json) from the workspace."""
    p = Path(path)
    if p.is_dir():
        out = []
        for f in sorted(p.rglob("*")):
            if f.is_file() and f.suffix.lower() in {".md", ".txt", ".json", ".rst"}:
                out.append(f"# {f}\n" + f.read_text(errors="ignore")[:4000])
        return "\n\n".join(out)[:_MAX_CHARS]
    return p.read_text(errors="ignore")[:_MAX_CHARS]


async def crawl_source(source_url: str | None, repo_url: str | None,
                       docs_path: str | None) -> str:
    parts: list[str] = []
    if repo_url:
        parts.append(await crawl_github(repo_url))
    if source_url and source_url != repo_url:
        try:
            parts.append("# Live site\n" + (await crawl_url(source_url))[:8000])
        except Exception as exc:  # site may be down; repo material still usable
            log.warning("Live-site crawl failed for %s: %s", source_url, exc)
    if docs_path:
        parts.append("# Uploaded docs\n" + crawl_docs_path(docs_path))
    if not parts:
        raise ValueError("No source provided (need repo_url, source_url, or docs).")
    return "\n\n".join(parts)[:_MAX_CHARS]


# ── Profile generation ──────────────────────────────────────────────────────
async def build_profile(raw_material: str) -> dict[str, Any]:
    profile = await llm.chat_json(
        _SYSTEM,
        f"PRODUCT SOURCE MATERIAL:\n\n{raw_material}",
        temperature=0.2,
        max_tokens=2500,
    )
    return profile


def profile_to_embed_text(profile: dict[str, Any]) -> str:
    return json.dumps(profile, indent=2)[:6000]


async def analyze_product(session: AsyncSession, product_id: int) -> dict[str, Any]:
    """Full pipeline: crawl → LLM profile → DB row + embedding. Returns profile."""
    product = await session.get(Product, product_id)
    if not product:
        raise LookupError(f"Product {product_id} not found")
    product.status = "analyzing"
    await session.commit()

    try:
        raw = await crawl_source(product.source_url, product.repo_url,
                                 product.docs_path)
        profile = await build_profile(raw)
    except Exception as exc:
        product.status = "failed"
        product.profile_json = {"error": str(exc)}
        await session.commit()
        raise

    product.profile_json = profile
    product.one_line_pitch = profile.get("one_line_pitch", "")
    product.status = "ready"
    try:
        vecs = await llm.embed([profile_to_embed_text(profile)])
        if vecs:
            product.profile_embedding = vecs[0]
    except Exception as exc:  # embeddings are an enhancement, not a blocker
        log.warning("Embedding failed for product %s: %s", product_id, exc)
    await session.commit()
    await session.refresh(product)
    return profile
