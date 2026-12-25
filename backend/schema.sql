-- OUTRUN database schema (PostgreSQL 16 + pgvector)
-- Applied via: psql $DATABASE_URL -f backend/schema.sql
-- (Equivalent Alembic migration lives in backend/alembic/versions/)

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- Enumerations
-- ---------------------------------------------------------------------------
DO $$ BEGIN
    CREATE TYPE autopilot_mode AS ENUM ('draft_only', 'auto_content_only', 'full_autopilot');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE lead_stage AS ENUM
        ('discovered', 'researched', 'queued', 'contacted', 'follow_up_1',
         'follow_up_2', 'replied', 'interested', 'qualified', 'meeting',
         'negotiating', 'won', 'lost', 'unsubscribed', 'bounced');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE outreach_track AS ENUM ('acquisition', 'white_label', 'both');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE content_status AS ENUM
        ('idea', 'scripting', 'rendering', 'ready', 'scheduled',
         'published', 'failed', 'paused');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE content_kind AS ENUM
        ('vertical_video', 'x_post', 'x_thread', 'ig_carousel', 'ig_reel',
         'yt_short', 'blog');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE reply_intent AS ENUM
        ('acquisition_interest', 'white_label_interest', 'technical_question',
         'objection', 'spam', 'unsubscribe', 'neutral');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE channel AS ENUM ('email', 'x', 'youtube', 'instagram', 'web');
EXCEPTION WHEN duplicate_object THEN null; END $$;

-- ---------------------------------------------------------------------------
-- Products & generated strategy
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS products (
    id              BIGSERIAL PRIMARY KEY,
    name            TEXT NOT NULL,
    source_url      TEXT,                       -- live URL, GitHub repo, or doc upload
    repo_url        TEXT,
    docs_path       TEXT,                       -- uploaded spec / docs location
    status          TEXT NOT NULL DEFAULT 'pending',  -- pending|analyzing|ready|failed
    one_line_pitch  TEXT,
    profile_json    JSONB NOT NULL DEFAULT '{}'::jsonb,   -- product_profile.json
    profile_embedding vector(1536),             -- semantic retrieval for grounding
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_products_profile_gin ON products USING gin (profile_json);
CREATE INDEX IF NOT EXISTS idx_products_embedding ON products
    USING ivfflat (profile_embedding vector_cosine_ops) WITH (lists = 100);

-- ---------------------------------------------------------------------------
-- Lead CRM
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS leads (
    id               BIGSERIAL PRIMARY KEY,
    product_id       BIGINT REFERENCES products(id) ON DELETE SET NULL,
    company          TEXT NOT NULL,
    contact_name     TEXT,
    email            TEXT,
    x_handle         TEXT,
    role             TEXT,                      -- "VP Engineering", "Head of Corp Dev"
    domain           TEXT GENERATED ALWAYS AS (
                         split_part(coalesce(email, ''), '@', 2)) STORED,
    fit_reason       TEXT,                      -- why this prospect fits (grounded)
    track           outreach_track NOT NULL DEFAULT 'both',
    stage            lead_stage NOT NULL DEFAULT 'discovered',
    score            REAL NOT NULL DEFAULT 0,   -- 0..1 fit score
    source           TEXT,                      -- 'github_topics', 'crunchbase', ...
    last_contacted   TIMESTAMPTZ,
    next_follow_up_at TIMESTAMPTZ,
    follow_up_count  INT NOT NULL DEFAULT 0,    -- 0..3 (Day 3/7/14)
    paused           BOOLEAN NOT NULL DEFAULT FALSE,
    notes            TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (product_id, email),
    UNIQUE (product_id, x_handle)
);
CREATE INDEX IF NOT EXISTS idx_leads_stage ON leads (stage);
CREATE INDEX IF NOT EXISTS idx_leads_followup ON leads (next_follow_up_at)
    WHERE paused = FALSE AND stage IN ('contacted','follow_up_1','follow_up_2');

-- ---------------------------------------------------------------------------
-- Outreach queue & touch log
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach_queue (
    id            BIGSERIAL PRIMARY KEY,
    lead_id       BIGINT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    channel       channel NOT NULL DEFAULT 'email',
    track         outreach_track NOT NULL DEFAULT 'both',
    step          TEXT NOT NULL DEFAULT 'initial',  -- initial | follow_up_1 | follow_up_2
    subject       TEXT,
    body          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'draft',    -- draft|approved|sending|sent|failed|halted
    error         TEXT,
    scheduled_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at       TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (lead_id, channel, step)                 -- one message per step per channel
);
CREATE INDEX IF NOT EXISTS idx_queue_ready ON outreach_queue (scheduled_at)
    WHERE status IN ('draft','approved');

CREATE TABLE IF NOT EXISTS touches (               -- immutable outbound history
    id             BIGSERIAL PRIMARY KEY,
    lead_id        BIGINT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    channel        channel NOT NULL,
    direction      TEXT NOT NULL CHECK (direction IN ('outbound','inbound')),
    external_id    TEXT,                            -- message-id / tweet id
    subject        TEXT,
    body           TEXT,
    intent         reply_intent,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_touches_lead ON touches (lead_id, created_at DESC);

-- ---------------------------------------------------------------------------
-- Content calendar & rendered media
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS content_calendar (
    id              BIGSERIAL PRIMARY KEY,
    product_id      BIGINT REFERENCES products(id) ON DELETE SET NULL,
    kind            content_kind NOT NULL,
    title           TEXT NOT NULL,
    hook            TEXT,
    script          TEXT,
    caption         TEXT,
    hashtags        TEXT[] NOT NULL DEFAULT '{}',
    cta             TEXT,
    status          content_status NOT NULL DEFAULT 'idea',
    scheduled_at    TIMESTAMPTZ,
    published_at    TIMESTAMPTZ,
    platform_post_id TEXT,                          -- YT video id / IG media id / X tweet id
    channel         channel,
    learnings_used  JSONB NOT NULL DEFAULT '[]'::jsonb,  -- content_learnings ids injected
    error           TEXT,
    retries         INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (channel, platform_post_id)              -- idempotent publish
);
CREATE INDEX IF NOT EXISTS idx_calendar_status ON content_calendar (status, scheduled_at);

CREATE TABLE IF NOT EXISTS renders (               -- pipeline artifacts
    id           BIGSERIAL PRIMARY KEY,
    calendar_id  BIGINT NOT NULL REFERENCES content_calendar(id) ON DELETE CASCADE,
    aspect       TEXT NOT NULL DEFAULT '9:16',
    video_path   TEXT,
    audio_path   TEXT,
    caption_path TEXT,
    thumbnail_path TEXT,
    duration_s   REAL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Retention analytics & learning loop
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS retention_snapshots (
    id            BIGSERIAL PRIMARY KEY,
    calendar_id   BIGINT NOT NULL REFERENCES content_calendar(id) ON DELETE CASCADE,
    channel       channel NOT NULL,
    age_hours     INT NOT NULL,                    -- 24 | 72 | 168
    platform      TEXT NOT NULL,                   -- 'youtube' | 'instagram'
    metrics       JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- e.g. {"elapsedVideoTimeRatio":[...], "avg_watch_time":8.4,
    --       "dropoffs":[{"t":2.1,"delta":0.42}]}
    dropoff_events JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (calendar_id, age_hours, platform)
);

CREATE TABLE IF NOT EXISTS content_learnings (
    id          BIGSERIAL PRIMARY KEY,
    product_id  BIGINT REFERENCES products(id) ON DELETE CASCADE,
    learning    TEXT NOT NULL,                     -- actionable, imperative form
    evidence    JSONB NOT NULL DEFAULT '{}'::jsonb,-- snapshot refs / percentages
    strength    REAL NOT NULL DEFAULT 0.5,         -- confidence 0..1
    embedding   vector(1536),
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_learnings_embedding ON content_learnings
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS idx_learnings_active ON content_learnings (product_id)
    WHERE active = TRUE;

-- ---------------------------------------------------------------------------
-- Conversations (24/7 inbox autopilot)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS conversations (
    id             BIGSERIAL PRIMARY KEY,
    lead_id        BIGINT REFERENCES leads(id) ON DELETE SET NULL,
    channel        channel NOT NULL,
    external_key   TEXT NOT NULL,                  -- thread id / in-reply-to
    subject        TEXT,
    intent         reply_intent,
    status         TEXT NOT NULL DEFAULT 'open',   -- open|waiting|auto_replied|founder_notified|closed
    last_activity  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (channel, external_key)
);

CREATE TABLE IF NOT EXISTS messages (
    id              BIGSERIAL PRIMARY KEY,
    conversation_id BIGINT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    direction       TEXT NOT NULL CHECK (direction IN ('inbound','outbound')),
    external_id     TEXT NOT NULL,                 -- email Message-ID / tweet id
    sender          TEXT,
    body            TEXT NOT NULL,
    intent          reply_intent,
    auto_generated  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (external_id)                           -- dedup: never process twice
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages (conversation_id, created_at);

-- ---------------------------------------------------------------------------
-- Idempotency: every external event we ever processed
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS processed_events (
    id           BIGSERIAL PRIMARY KEY,
    event_id     TEXT NOT NULL UNIQUE,             -- "gmail:<msgid>" "x:<tweetid>" ...
    source       TEXT NOT NULL,
    payload_hash TEXT,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- OAuth tokens (ciphertext from Fernet encryption, never plaintext)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS oauth_tokens (
    id             BIGSERIAL PRIMARY KEY,
    provider       TEXT NOT NULL,                  -- gmail | x | youtube | instagram
    account_ref    TEXT NOT NULL DEFAULT 'default',
    enc_token      TEXT NOT NULL,                  -- Fernet(enc(JSON))
    scopes         TEXT[] NOT NULL DEFAULT '{}',
    expires_at     TIMESTAMPTZ,
    refreshed_at   TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider, account_ref)
);

-- ---------------------------------------------------------------------------
-- Global settings (mode flag, kill switch, rate limits)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO settings (key, value) VALUES
    ('autopilot_mode', '"draft_only"'::jsonb),          -- guardrail #1: safe default
    ('paused', 'false'::jsonb),                          -- kill switch
    ('rate_limits', '{"email_per_hour": 12, "x_per_day": 20, "domain_per_day": 3}'::jsonb)
ON CONFLICT (key) DO NOTHING;

-- ---------------------------------------------------------------------------
-- Audit log (who flipped mode, what was sent)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id         BIGSERIAL PRIMARY KEY,
    actor      TEXT NOT NULL DEFAULT 'system',
    action     TEXT NOT NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log (created_at DESC);
