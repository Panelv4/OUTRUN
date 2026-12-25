"""Module 3 — Content Generation & Auto-Publishing Engine.

Script (with retention learnings injected) → TTS voiceover → captions →
9:16 render (ffmpeg) → calendar → auto-publish (YouTube Shorts / IG Reels /
X) behind the mode gate. Idempotent: a calendar row with platform_post_id is
never re-posted.
"""
from __future__ import annotations

import logging
import os
import subprocess
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.config import get_settings
from app.guardrails import assert_can_send, verify_grounded
from app.models import (
    Channel, ContentCalendar, ContentKind, ContentStatus, Product, Render,
)
from app.services import instagram as ig_svc
from app.services import x as x_svc
from app.services import youtube as yt_svc

settings = get_settings()
log = logging.getLogger("outrun.content")
MEDIA_DIR = Path(os.environ.get("MEDIA_DIR", "/media/outrun"))
MEDIA_DIR.mkdir(parents=True, exist_ok=True)


# ── Scripting (learnings injected by analytics module) ──────────────────────
async def generate_script(session: AsyncSession, product_id: int,
                          kind: ContentKind = ContentKind.yt_short,
                          topic_hint: str | None = None) -> ContentCalendar:
    from app.modules.analytics import get_top_learnings

    product = await session.get(Product, product_id)
    if not product or product.status != "ready":
        raise RuntimeError("Product profile not ready — run analyzer first.")
    profile = product.profile_json
    theme = profile.get("visual_narrative_theme", {})
    learnings = await get_top_learnings(session, product_id, limit=6)
    learning_text = "\n".join(f"- ({l.strength:.1f}) {l.learning}" for l in learnings) \
        or "- none yet"

    system = (
        "You are a short-form video strategist for M&A/white-label deals. "
        "Write a 15–60s vertical video script. Hook in the first 1.5 seconds. "
        "Use ONLY product facts. Obey every retention learning below. Reply "
        'JSON: {"title":str,"hook":str,"script":str,"caption":str,'
        '"hashtags":[str],"cta":str}. Script lines separated by \\n, each <12s spoken.'
    )
    user = (
        f"PRODUCT: {product.one_line_pitch}\nPROFILE: {profile}\n"
        f"THEME/HOOKS: {theme.get('hook_templates')} PILLARS: {theme.get('content_pillars')}\n"
        f"MANDATORY RETENTION LEARNINGS:\n{learning_text}\n"
        f"FORMAT: {kind.value}. TOPIC HINT: {topic_hint or 'highest-value demo moment'}"
    )
    out = await llm.chat_json(system, user, temperature=0.6, max_tokens=1200)

    ok, violations = await verify_grounded(out.get("script", ""), profile)
    if not ok:
        log.warning("Script ungrounded claims product=%s: %s", product_id, violations)

    row = ContentCalendar(
        product_id=product_id, kind=kind, channel=_kind_channel(kind),
        title=out.get("title", "Untitled"), hook=out.get("hook"),
        script=out.get("script"), caption=out.get("caption"),
        hashtags=out.get("hashtags", []), cta=out.get("cta"),
        status=ContentStatus.scripting,
        learnings_used=[l.id for l in learnings],
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


def _kind_channel(kind: ContentKind) -> Channel:
    return {ContentKind.yt_short: Channel.youtube, ContentKind.vertical_video: Channel.youtube,
            ContentKind.ig_reel: Channel.instagram, ContentKind.ig_carousel: Channel.instagram,
            ContentKind.x_post: Channel.x, ContentKind.x_thread: Channel.x,
            ContentKind.blog: Channel.web}[kind]


# ── Text-to-speech ──────────────────────────────────────────────────────────
async def synthesize_voiceover(text: str, out_path: Path) -> Path:
    """ElevenLabs if configured, else OpenAI TTS. Raises if neither is set."""
    if settings.tts_provider == "elevenlabs" and settings.elevenlabs_api_key:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{settings.elevenlabs_voice_id}"
        async with httpx.AsyncClient(timeout=180) as c:
            r = await c.post(url, headers={"xi-api-key": settings.elevenlabs_api_key,
                                           "Content-Type": "application/json"},
                             json={"text": text, "model_id": "eleven_multilingual_v2"})
            r.raise_for_status()
            out_path.write_bytes(r.content)
        return out_path
    if settings.llm_api_key:
        async with httpx.AsyncClient(timeout=180) as c:
            r = await c.post(f"{settings.llm_base_url}/audio/speech",
                             headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                             json={"model": "tts-1", "voice": settings.openai_tts_voice,
                                   "input": text[:3900], "response_format": "mp3"})
            r.raise_for_status()
            out_path.write_bytes(r.content)
        return out_path
    raise RuntimeError("No TTS provider configured (set ELEVENLABS_* or LLM_API_KEY).")


# ── Captions (Whisper if available, else deterministic timed fallback) ─────
async def transcribe_captions(audio_path: Path, script: str) -> Path:
    """Try Whisper API; fall back to evenly-timed SRT built from the script."""
    srt_path = audio_path.with_suffix(".srt")
    if settings.llm_api_key:
        try:
            async with httpx.AsyncClient(timeout=300) as c:
                with open(audio_path, "rb") as f:
                    r = await c.post(
                        f"{settings.llm_base_url}/audio/transcriptions",
                        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                        files={"file": (audio_path.name, f, "audio/mpeg")},
                        data={"model": "whisper-1", "response_format": "srt"})
                r.raise_for_status()
                srt_path.write_text(r.text, encoding="utf-8")
                return srt_path
        except Exception as exc:
            log.warning("Whisper failed, using fallback captions: %s", exc)
    lines = [l.strip() for l in script.splitlines() if l.strip()] or [script]
    per = 3.0
    def ts(s: float) -> str:
        h, m, sec = int(s // 3600), int(s % 3600 // 60), s % 60
        return f"{h:02d}:{m:02d}:{int(sec):02d},{int(round((sec % 1) * 1000)):03d}"
    srt = "\n".join(
        f"{i+1}\n{ts(i*per)} --> {ts((i+1)*per)}\n{textwrap.fill(l, 32)}\n"
        for i, l in enumerate(lines))
    srt_path.write_text(srt, encoding="utf-8")
    return srt_path


# ── 9:16 render via ffmpeg ──────────────────────────────────────────────────
def _ffmpeg(*args: str) -> None:
    subprocess.run([settings.ffmpeg_path, "-y", *args],
                   check=True, capture_output=True, text=True)


async def render_vertical_video(session: AsyncSession, calendar_id: int) -> Render:
    cal = await session.get(ContentCalendar, calendar_id)
    if not cal or not cal.script:
        raise LookupError("Calendar item / script not found")
    product = await session.get(Product, cal.product_id) if cal.product_id else None
    palette = {}
    if product:
        palette = product.profile_json.get("visual_narrative_theme", {}).get("color_palette", {})
    bg = palette.get("background", "#0B0F19").lstrip("#")
    fg = palette.get("text", "#FFFFFF").lstrip("#")

    cal.status = ContentStatus.rendering
    await session.commit()
    work = MEDIA_DIR / f"cal{calendar_id}"
    work.mkdir(parents=True, exist_ok=True)
    audio = await synthesize_voiceover(cal.script, work / "voice.mp3")
    srt = await transcribe_captions(audio, cal.script)
    video = work / "final_9x16.mp4"

    # 1080x1920 canvas, brand colour, burned-in captions. ffmpeg required.
    vf = (f"color=c=0x{bg}:s=1080x1920:r=30,subtitles='{srt}':"
          f"force_style='FontSize=22,PrimaryColour=0x{fg},Alignment=2,MarginV=260'")
    _ffmpeg("-i", str(audio), "-f", "lavfi", "-i", vf.split(",subtitles=")[0],
            "-vf", vf.split(",", 1)[1], "-t", "60", "-shortest",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video))
    thumb = work / "thumb.jpg"
    _ffmpeg("-ss", "1", "-i", str(video), "-frames:v", "1", str(thumb))

    row = Render(calendar_id=calendar_id, aspect="9:16", video_path=str(video),
                 audio_path=str(audio), caption_path=str(srt),
                 thumbnail_path=str(thumb))
    session.add(row)
    cal.status = ContentStatus.ready
    await session.commit()
    await session.refresh(row)
    return row


# ── Publishing ──────────────────────────────────────────────────────────────
async def publish_content(session: AsyncSession, calendar_id: int,
                          public_video_url: str | None = None) -> str:
    """Publish behind the mode gate. Idempotent via platform_post_id."""
    cal = await session.get(ContentCalendar, calendar_id)
    if not cal:
        raise LookupError(f"Content {calendar_id} not found")
    if cal.platform_post_id:  # guardrail #2: never double-post
        return cal.platform_post_id
    try:
        await assert_can_send(session, "content")
    except PermissionError as exc:
        cal.status = ContentStatus.paused if cal.status != ContentStatus.failed else cal.status
        cal.error = str(exc)
        await session.commit()
        raise

    render = (await session.execute(
        select(Render).where(Render.calendar_id == calendar_id)
        .order_by(Render.id.desc()).limit(1))).scalar_one_or_none()
    post_id: str

    if cal.channel == Channel.youtube:
        if not render or not render.video_path:
            raise RuntimeError("Render the video before publishing to YouTube.")
        post_id = await yt_svc.upload_video(
            session, file_path=render.video_path, title=cal.title,
            description=(cal.caption or "") + "\n" + " ".join(cal.hashtags or []),
            tags=cal.hashtags, privacy="public")
    elif cal.channel == Channel.instagram:
        if not public_video_url:
            raise RuntimeError(
                "Instagram Graph API needs a PUBLIC video_url — host the mp4 "
                "(S3/R2/CDN) and pass public_video_url. See README.")
        caption = (cal.caption or cal.title) + "\n" + " ".join(cal.hashtags or [])
        post_id = await ig_svc.publish_reel(session, video_url=public_video_url,
                                            caption=caption)
    elif cal.channel == Channel.x:
        text = (cal.caption or cal.script or cal.title)[:280]
        post_id = await x_svc.post_tweet(session, text)
    else:
        raise RuntimeError(f"Publishing not implemented for channel={cal.channel}")

    cal.platform_post_id = post_id
    cal.status = ContentStatus.published
    cal.published_at = datetime.now(timezone.utc)
    cal.error = None
    await session.commit()
    return post_id


async def publish_due(session: AsyncSession, limit: int = 20,
                      public_video_url: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    ids = (await session.execute(
        select(ContentCalendar.id).where(
            ContentCalendar.status == ContentStatus.scheduled,
            ContentCalendar.scheduled_at <= now)
        .order_by(ContentCalendar.scheduled_at).limit(limit))).scalars().all()
    out = {"published": 0, "blocked": 0, "failed": 0}
    for cid in ids:
        try:
            await publish_content(session, cid, public_video_url=public_video_url)
            out["published"] += 1
        except PermissionError:
            out["blocked"] += 1
        except Exception as exc:
            cal = await session.get(ContentCalendar, cid)
            if cal:
                cal.status = ContentStatus.failed
                cal.retries += 1
                cal.error = str(exc)[:500]
                await session.commit()
            out["failed"] += 1
    return out
