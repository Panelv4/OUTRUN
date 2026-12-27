# OUTRUN

**24/7 autonomous Growth, Content, and M&A / White-Label Outreach.**

Give OUTRUN a product (GitHub repo, live URL, or spec) and it will:

1. **Analyze** it → brand theme, ICP, technical moat, 3-tier GTM/deal strategy (`product_profile.json`)
2. **Outreach** → hyper-personalized Acquisition / White-Label pitches to qualified prospects (Email + X), Day 3/7/14 follow-ups that halt on reply
3. **Content** → script → TTS → captions → 9:16 render → auto-publish (YouTube Shorts, IG Reels, X)
4. **Learn** → pull retention at 24h/72h/7d, detect exact drop-off timestamps, rewrite future scripts
5. **Inbox autopilot** → classify Gmail/X replies, auto-reply grounded in the profile, ping the founder on high-intent

> ⚠️ **Safety first:** OUTRUN boots in **`draft_only`** mode. Nothing sends or publishes until you
> explicitly flip the mode in the dashboard. One click on **⏻ Pause everything**
> (or `POST /api/pause`) halts all outbound work immediately.

Architecture diagram: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

---

## Quick start (Docker)

```bash
cp .env.example .env          # fill LLM + secrets (see below)
docker compose up --build     # postgres(pgvector) · redis · api · worker · scheduler · web
```

- Dashboard: http://localhost:3000
- API + OpenAPI docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

Optional demo data:

```bash
docker compose exec api python -m scripts.seed_demo
docker compose exec api python -m scripts.import_leads leads.csv 1
```

### Local (non-Docker) dev

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt pgserver
cd backend && .venv/bin/python -m scripts.dev_db      # local Postgres 16 + pgvector on :55432
cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000 &
cd backend && .venv/bin/celery -A app.workers.celery_app worker --loglevel=info &
cd backend && .venv/bin/celery -A app.workers.celery_app beat --loglevel=info &
cd frontend && npm ci && npm run dev
```

Without Docker: `scripts/dev_db.py` starts a bundled Postgres (`pip install pgserver`)
and applies `schema.sql`. Redis is optional for the dashboard — the rate limiter
fails open — but Celery workers need a broker, so the API analyses inline instead.
Point `.env` at `127.0.0.1:55432`. The dashboard calls the API through a Next
rewrite (`/api/*` → `http://127.0.0.1:8000`), so the browser needs no API host.
Real sending, publishing and analysis need provider OAuth keys and `LLM_API_KEY`.

Host prerequisites for rendering: `ffmpeg`, `chromium` (apt: `ffmpeg chromium`).
Remotion alternative: set `REMOTION_ENTRY` and swap `content.render_vertical_video` —
the ffmpeg path is the zero-Node default.

---

## Environment (`.env`)

Copy [`.env.example`](.env.example). Generate secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"        # SECRET_KEY
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # reference only — OUTRUN derives its key from SECRET_KEY via HKDF
```

LLM layer is OpenAI-compatible: set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`
(and optionally `LLM_EMBEDDING_MODEL`, default `text-embedding-3-small`, 1536-dim).

---

## OAuth setup (step by step)

Connect each account from **Dashboard → Settings → Connect**, after registering
the redirect URI below in the provider console. Tokens are stored
Fernet-encrypted in Postgres (`oauth_tokens.enc_token`) and auto-refreshed.

### Gmail — `http://localhost:8000/api/oauth/gmail/callback`

1. [Google Cloud Console](https://console.cloud.google.com/) → create/select project.
2. **APIs & Services → Library**: enable **Gmail API** (and **Pub/Sub API** if using push).
3. **OAuth consent screen**: External, add yourself as a test user; scopes:
   `gmail.send`, `gmail.readonly`, `gmail.modify`.
4. **Credentials → Create → OAuth client ID (Web application)** → Authorized redirect URI:
   `http://localhost:8000/api/oauth/gmail/callback`.
5. Put ID/secret in `.env` (`GMAIL_CLIENT_ID/SECRET`), restart api, click **Connect Gmail**
   in the dashboard, approve with *offline access* (prompt=consent is set in code).
6. **Real-time inbox (recommended):** `POST https://gmail.googleapis.com/gmail/v1/users/me/watch`
   with a Pub/Sub topic → create a push subscription to
   `https://YOUR-BASE/api/inbox/webhook/gmail-pubsub` → set `GMAIL_TOPIC`.
   Without Pub/Sub, the poller runs every `GMAIL_POLL_INTERVAL_S` (default 60s).

### X (Twitter) — `http://localhost:8000/api/oauth/x/callback`

1. [developer.x.com](https://developer.x.com) → Project + App (pay attention: **Paid/Basic tier**
   is required for API v2 write access).
2. App settings → **User authentication settings**: OAuth 2.0, app type **Web App / Automated App**,
   scopes: `tweet.read tweet.write users.read dm.read dm.write offline.access`,
   callback URI: `http://localhost:8000/api/oauth/x/callback`.
3. Keys → Client ID + Client Secret → `.env` (`X_CLIENT_ID/SECRET`).
4. Dashboard → **Connect X** (PKCE S256 flow handled by `/api/oauth/x/authorize`).
5. Set `X_USER_ID` (numeric) in env so the mention poller can run.

### YouTube — `http://localhost:8000/api/oauth/youtube/callback`

1. Same GCP project → enable **YouTube Data API v3** + **YouTube Analytics API**.
2. OAuth consent: add scope `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`
   (already requested in code). If the channel is unverified, uploads default to
   private — OUTRUN sends `privacyStatus` from the upload call; set your channel public
   or complete YouTube's unverified-app audit for instant public uploads.
3. Web OAuth client with redirect `http://localhost:8000/api/oauth/youtube/callback`
   → `.env` (`YOUTUBE_CLIENT_ID/SECRET`) → dashboard **Connect YouTube**.

### Instagram — `http://localhost:8000/api/oauth/instagram/callback`

1. Requirements: **Instagram Business/Creator account** linked to a Facebook Page.
2. [developers.facebook.com](https://developers.facebook.com) → create app → add
   **Instagram Graph API** product. Permissions:
   `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`,
   `pages_show_list`. Complete App Review for production access.
3. Valid OAuth Redirect URI: `http://localhost:8000/api/oauth/instagram/callback`.
4. `.env`: `INSTAGRAM_CLIENT_ID/SECRET` + `INSTAGRAM_BUSINESS_ACCOUNT_ID`
   (the IG user id: `GET /me/accounts` → Page → `instagram_business_account`).
5. Dashboard → **Connect Instagram** (code exchanged for a 60-day long-lived token automatically).
6. ⚠️ Reels publish needs a **public `video_url`**: host renders on S3/R2/CDN,
   set `PUBLIC_MEDIA_BASE_URL`, or pass `public_video_url` to
   `POST /api/content/{id}/publish?public_video_url=…`.

---

## Repository layout

```
outrun/
├── docker-compose.yml            api · worker · scheduler · postgres(pgvector) · redis · web
├── .env.example                  every key documented
├── docs/ARCHITECTURE.md          ASCII system diagram + guardrails
├── backend/
│   ├── schema.sql                canonical DDL (products, leads, queue, calendar,
│   │                             retention, content_learnings+vector, conversations,
│   │                             messages, processed_events, oauth_tokens, settings)
│   ├── alembic/                  day-2 migrations (initial = schema.sql)
│   ├── requirements.txt · Dockerfile (ffmpeg + chromium baked in)
│   ├── scripts/seed_demo.py · import_leads.py
│   └── app/
│       ├── config.py · db.py · crypto.py (Fernet) · llm.py · rate_limit.py (Redis)
│       ├── guardrails.py         mode gate · kill switch · idempotency · grounding check
│       ├── models.py             SQLAlchemy 2.0 (maps schema.sql 1:1)
│       ├── services/             oauth · email(Gmail) · x · youtube · instagram
│       ├── modules/              analyzer · outreach · content · analytics · inbox
│       ├── workers/              celery_app (beat) · tasks
│       └── routes/               product · leads · content · analytics · inbox · settings · oauth
└── frontend/                     Next.js (App Router) + Tailwind dashboard
    └── app/  (overview · leads · content · analytics · settings)  components/  lib/
```

## How the loops work

- **Beat schedule** (`workers/celery_app.py`): inbox poll (60s) → due outreach sends (5m) →
  due publishes (5m) → retention pulls (1h, boundaries 24h/72h/7d).
- **Retention → better videos:** `analytics.pull_due` stores snapshots, finds drop-offs
  (YT `audienceWatchRatio` deltas; IG avg-watch/plays), asks the LLM for imperative rules,
  embeds them into `content_learnings`, and `content.generate_script` injects the top-6
  into the next prompt. Watch it live on the **Retention** page.
- **Outreach:** `draft_outreach` grounds every claim (`guardrails.verify_grounded` flags
  hallucinations), schedules Day 3/7/14 follow-ups, and `inbox.process_inbound` calls
  `halt_lead_outreach` the instant any reply lands.

## Guardrails (non-negotiable, enforced in code)

1. **Mode gate** — `autopilot_mode`: `draft_only` (default) | `auto_content_only` | `full_autopilot`.
2. **Idempotency** — `processed_events.event_id UNIQUE`, `messages.external_id UNIQUE`,
   `content_calendar(platform_post_id)` unique per channel. Retries never double-send.
3. **API compliance** — tokens encrypted at rest, auto-refresh, Redis rate limits
   (12 emails/hr, 3/domain/day, 20 X posts/day) with backoff in the LLM/platform clients.
4. **No hallucinated specs** — outreach, scripts, and replies are checked against
   `product_profile.json`; flagged drafts wait for human review.
5. **Kill switch** — dashboard button or `POST /api/pause` halts all outbound workers.

## API quick reference

| Area | Endpoints |
|---|---|
| Product | `POST /api/product` · `GET /api/product[/{id}]` · `POST /api/product/{id}/analyze` |
| Leads | `POST/GET /api/leads` · `POST /api/leads/import-csv` · `POST /api/leads/{id}/draft` · `POST /api/leads/{id}/send` |
| Content | `POST /api/content/generate` · `POST /api/content/{id}/render\|approve\|publish` |
| Analytics | `GET /api/analytics/retention\|learnings` · `POST /api/analytics/pull/{id}` |
| Inbox | `GET /api/inbox/conversations[/{id}/messages]` · `POST /api/inbox/poll` · `POST /api/inbox/webhook/gmail-pubsub` |
| Settings | `GET /api/settings` · `PUT /api/settings/mode` · `POST /api/pause\|resume` |
| OAuth | `GET /api/oauth/status` · `GET /api/oauth/{provider}/authorize\|callback` |

Full interactive docs at `/docs` once the API is running.
