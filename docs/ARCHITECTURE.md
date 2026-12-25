# OUTRUN — System Architecture

```
                          ┌────────────────────────────────────────────────────────────┐
                          │                      OPERATOR (Human)                      │
                          │   Next.js Dashboard — mode toggle · kill switch · CRM     │
                          └───────────────┬────────────────────────────▲───────────────┘
                                          │ REST /api/*                │ WebSocket / SSE
                                          ▼                            │
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                  FASTAPI  (api container)                               │
│  /api/product  /api/leads  /api/content  /api/analytics  /api/inbox                    │
│  /api/settings (autopilot_mode, /api/pause kill switch)  /api/oauth/*                  │
│  ── auth: session cookie · tokens encrypted at rest (Fernet) ──                         │
└───────────────┬─────────────────────────────────┬───────────────────────────────────────┘
                │ enqueue                         │ read / mutate
                ▼                                 ▼
┌───────────────────────────────┐   ┌───────────────────────────────────────────────────┐
│  REDIS  (broker + result +    │   │  POSTGRES + pgvector (system of record)           │
│  rate-limit counters)         │   │                                                   │
└───────┬───────────────┬───────┘   │  products · product_profile (vector)              │
        │               │           │  leads (CRM) · outreach_queue · touches          │
        │               │           │  content_calendar · videos · retention_snapshots  │
        │               │           │  content_learnings (vector) · conversations      │
        │               │           │  messages · processed_events (UNIQUE event_id)    │
        │               │           │  oauth_tokens (encrypted) · settings              │
        ▼               ▼           └───────────────────────────────────────────────────┘
┌──────────────────┐ ┌──────────────────────────────────────────────────────────────────┐
│ CELERY BEAT      │ │  CELERY WORKERS (worker container)                               │
│ (scheduler)      │ │                                                                  │
│ • analyze_product│ │  STATE MACHINE (durable, re-queued on crash)                     │
│ • outreach_follow│ │                                                                  │
│ • retention_pull │ │  analyzer ──▶ outreach ──▶ content ──▶ publish ──▶ analytics     │
│ • inbox_poll     │ │      ▲                                      │        │          │
│ • follow_up_d3/7/14       └────── content_learnings injected ◄────┴────────┘          │
└──────────────────┘                                                                   │
        │ heartbeat / task dispatch                                                     │
        ▼                                                                               │
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                              AUTONOMOUS MODULES                                       │
│                                                                                       │
│  modules/analyzer.py      repo/URL/docs crawl → product_profile.json (ICP, theme,     │
│                           GTM 3-tier plan) → pgvector embeddings                      │
│                                                                                       │
│  modules/outreach.py      lead scoring → hyper-personalized Acq/White-label drafts    │
│                           → strict rate limits + warmup → Day 3/7/14 follow-ups       │
│                           → HALT instantly on reply (dedup via processed_events)      │
│                                                                                       │
│  modules/content.py       script w/ learned hooks → TTS voiceover → captions (Whisper)│
│                           → Remotion/FFmpeg 9:16 render → calendar → auto-publish     │
│                                                                                       │
│  modules/analytics.py     24h/72h/7d jobs → YT elapsedVideoTimeRatio + IG Insights    │
│                           → detect drop-off ts → content_learnings (vector)           │
│                           → injected into next script prompt                          │
│                                                                                       │
│  modules/inbox.py         Gmail/IMAP + X mentions poll → intent classifier            │
│                           → grounded auto-reply · founder webhook on high-intent      │
│                           · never reply spam/unsub · idempotent by event_id           │
└───────────────────────────────────────────────────────────────────────────────────────┘
        │                                       │
        ▼                                       ▼
┌──────────────────────────┐   ┌───────────────────────────────────────────────────────┐
│  LLM LAYER               │   │  PLATFORM APIs (OAuth 2.0, tokens Fernet-encrypted,  │
│  LLM_BASE_URL/API_KEY/   │   │  auto-refresh, exponential backoff)                  │
│  MODEL (OpenAI-compat)   │   │  Gmail · X API v2 · YouTube Data+Analytics · IG Graph│
└──────────────────────────┘   └───────────────────────────────────────────────────────┘

GUARDRAILS
  1. autopilot_mode = draft_only (default) | auto_content_only | full_autopilot
  2. processed_events(event_id UNIQUE) → never double-post / double-reply
  3. all outbound passes through mode gate + /api/pause kill switch
  4. every claim in outreach/scripts grounded in product_profile.json (RAG check)
  5. rate limits per domain/platform in Redis with backoff
```
