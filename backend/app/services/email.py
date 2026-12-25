"""Gmail API integration (OAuth 2.0). Pub/Sub push OR polling worker reads
inbound; send uses messages.send with RFC822 base64url payload.
"""
from __future__ import annotations

import base64
import email.utils
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import oauth

settings = get_settings()
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


async def _auth_headers(session: AsyncSession) -> dict:
    tok = await oauth.get_valid_token(session, "gmail")
    if not tok:
        raise RuntimeError("Gmail not authorised. Connect account in dashboard.")
    return {"Authorization": f"Bearer {tok['access_token']}"}


async def send_email(session: AsyncSession, *, to: str, subject: str,
                     body_html: str, in_reply_to: str | None = None,
                     thread_id: str | None = None) -> str:
    msg = MIMEMultipart("alternative")
    msg["To"] = to
    msg["From"] = "me"
    msg["Subject"] = subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.attach(MIMEText(body_html, "html"))
    raw = _b64url(msg.as_bytes())

    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(
            f"{GMAIL_API}/messages/send",
            headers=await _auth_headers(session),
            json={"raw": raw, **({"threadId": thread_id} if thread_id else {})},
        )
        r.raise_for_status()
        return r.json()["id"]


async def fetch_unread(session: AsyncSession, max_results: int = 25) -> list[dict]:
    """Return raw Gmail message dicts for INBOX+UNREAD threads."""
    async with httpx.AsyncClient(timeout=60) as c:
        h = await _auth_headers(session)
        lst = await c.get(
            f"{GMAIL_API}/messages",
            headers=h,
            params={"q": "in:inbox is:unread", "maxResults": max_results},
        )
        lst.raise_for_status()
        ids = [m["id"] for m in lst.json().get("messages", [])]
        out = []
        for mid in ids:
            det = await c.get(f"{GMAIL_API}/messages/{mid}?format=metadata",
                              headers=h,
                              params={"metadataHeaders": ["From", "Subject",
                                                          "Message-ID",
                                                          "In-Reply-To",
                                                          "References",
                                                          "Date"]})
            det.raise_for_status()
            out.append(det.json())
        return out


def parse_gmail_message(msg: dict) -> dict:
    """Flatten Gmail metadata payload into {id, from, subject, headers...}."""
    headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
    return {
        "id": msg["id"],
        "thread_id": msg.get("threadId"),
        "from": headers.get("From", ""),
        "subject": headers.get("Subject", ""),
        "message_id": headers.get("Message-ID", ""),
        "in_reply_to": headers.get("In-Reply-To", ""),
        "references": headers.get("References", ""),
        "date": headers.get("Date", ""),
        "snippet": msg.get("snippet", ""),
    }


async def mark_read(session: AsyncSession, msg_id: str) -> None:
    async with httpx.AsyncClient(timeout=60) as c:
        await c.post(f"{GMAIL_API}/messages/{msg_id}/modify",
                     headers=await _auth_headers(session),
                     json={"removeLabelIds": ["UNREAD"]})


def extract_email_address(from_header: str) -> str:
    return email.utils.parseaddr(from_header)[1].lower()
