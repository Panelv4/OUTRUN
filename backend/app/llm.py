"""OpenAI-compatible LLM + embedding client (configurable via env).

Used by every autonomous module for reasoning, scripting, classification, and
grounding verification. All calls are retried with exponential backoff.
"""
from __future__ import annotations

import json
from typing import Any, Iterable

import httpx
from tenacity import (
    retry, retry_if_exception_type, stop_after_attempt, wait_exponential
)

from app.config import get_settings

settings = get_settings()

_JSON_HEADERS = {"Content-Type": "application/json"}


@retry(
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.HTTPStatusError)),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    stop=stop_after_attempt(4),
    reraise=True,
)
async def chat(
    system: str,
    user: str,
    *,
    temperature: float = 0.4,
    response_json: bool = False,
    max_tokens: int = 1500,
) -> str:
    """Single-turn chat completion. Returns raw text (JSON string if requested)."""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    payload: dict[str, Any] = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_json:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{settings.llm_base_url}/chat/completions",
            headers={**_JSON_HEADERS, "Authorization": f"Bearer {settings.llm_api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


async def chat_json(system: str, user: str, **kw: Any) -> dict[str, Any]:
    """Convenience wrapper that parses a JSON-mode response."""
    raw = await chat(system, user, response_json=True, **kw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # tolerate fenced ```json blocks
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1:
            return json.loads(raw[start:end + 1])
        raise


@retry(
    wait=wait_exponential(multiplier=1, min=1, max=20),
    stop=stop_after_attempt(3),
    reraise=True,
)
async def embed(texts: Iterable[str]) -> list[list[float]]:
    """Batch embed text → vectors of dimension settings.llm_embedding_dim."""
    text_list = [t for t in texts if t]
    if not text_list:
        return []
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{settings.llm_base_url}/embeddings",
            headers={**_JSON_HEADERS, "Authorization": f"Bearer {settings.llm_api_key}"},
            json={"model": settings.llm_embedding_model, "input": text_list},
        )
        resp.raise_for_status()
        data = resp.json()
    ordered = sorted(data["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in ordered]
