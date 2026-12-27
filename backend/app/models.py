"""SQLAlchemy 2.0 ORM models. These map 1:1 onto backend/schema.sql (the
canonical raw schema applied at init). No `create_all` at runtime — schema.sql
is the single source of truth for the live database.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, LargeBinary,
    Float, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import ENUM as PgEnum
from sqlalchemy.orm import DeclarativeBase, relationship
from pgvector.sqlalchemy import Vector


# ── Enums (names MUST match schema.sql) ────────────────────────────────────
class AutopilotMode(str, enum.Enum):
    draft_only = "draft_only"
    auto_content_only = "auto_content_only"
    full_autopilot = "full_autopilot"


class LeadStage(str, enum.Enum):
    discovered = "discovered"
    researched = "researched"
    queued = "queued"
    contacted = "contacted"
    follow_up_1 = "follow_up_1"
    follow_up_2 = "follow_up_2"
    replied = "replied"
    interested = "interested"
    qualified = "qualified"
    meeting = "meeting"
    negotiating = "negotiating"
    won = "won"
    lost = "lost"
    unsubscribed = "unsubscribed"
    bounced = "bounced"


class OutreachTrack(str, enum.Enum):
    acquisition = "acquisition"
    white_label = "white_label"
    both = "both"


class ContentStatus(str, enum.Enum):
    idea = "idea"
    scripting = "scripting"
    rendering = "rendering"
    ready = "ready"
    scheduled = "scheduled"
    published = "published"
    failed = "failed"
    paused = "paused"


class ContentKind(str, enum.Enum):
    vertical_video = "vertical_video"
    x_post = "x_post"
    x_thread = "x_thread"
    ig_carousel = "ig_carousel"
    ig_reel = "ig_reel"
    yt_short = "yt_short"
    blog = "blog"


class ReplyIntent(str, enum.Enum):
    acquisition_interest = "acquisition_interest"
    white_label_interest = "white_label_interest"
    technical_question = "technical_question"
    objection = "objection"
    spam = "spam"
    unsubscribe = "unsubscribe"
    neutral = "neutral"


class Channel(str, enum.Enum):
    email = "email"
    x = "x"
    youtube = "youtube"
    instagram = "instagram"
    web = "web"


def pg_enum(enum_cls: type[enum.Enum], name: str) -> PgEnum:
    """Bind an enum to the type name created by schema.sql.

    `create_type=False` because schema.sql owns the DDL. `values_callable` sends
    the lowercase member *values* instead of the member names.
    """
    return PgEnum(enum_cls, name=name, create_type=False,
                  values_callable=lambda cls: [m.value for m in cls])


# ── Base ────────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── Tables ──────────────────────────────────────────────────────────────────
class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    source_url = Column(Text)
    repo_url = Column(Text)
    docs_path = Column(Text)
    status = Column(String, nullable=False, default="pending")
    one_line_pitch = Column(Text)
    profile_json = Column(JSON, nullable=False, default=dict)
    profile_embedding = Column(Vector(1536))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=_now)

    leads = relationship("Lead", back_populates="product")
    calendar = relationship("ContentCalendar", back_populates="product")


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("product_id", "email", name="uq_leads_product_email"),
        UniqueConstraint("product_id", "x_handle", name="uq_leads_product_x"),
        Index("idx_leads_followup", "next_follow_up_at",
              postgresql_where=text("paused = false AND stage IN ('contacted','follow_up_1','follow_up_2')"),
              postgresql_using="btree"),
    )

    id = Column(Integer, primary_key=True)
    product_id = Column(ForeignKey("products.id", ondelete="SET NULL"))
    company = Column(String, nullable=False)
    contact_name = Column(String)
    email = Column(String)
    x_handle = Column(String)
    role = Column(String)
    fit_reason = Column(Text)
    track = Column(pg_enum(OutreachTrack, "outreach_track"), nullable=False,
                   default=OutreachTrack.both)
    stage = Column(pg_enum(LeadStage, "lead_stage"), nullable=False,
                   default=LeadStage.discovered)
    score = Column(Float, nullable=False, default=0.0)
    source = Column(String)
    last_contacted = Column(DateTime(timezone=True))
    next_follow_up_at = Column(DateTime(timezone=True))
    follow_up_count = Column(Integer, nullable=False, default=0)
    paused = Column(Boolean, nullable=False, default=False)
    notes = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=_now)

    product = relationship("Product", back_populates="leads")
    queue = relationship("OutreachQueue", back_populates="lead",
                         cascade="all, delete-orphan")
    touches = relationship("Touch", back_populates="lead",
                           cascade="all, delete-orphan")


class OutreachQueue(Base):
    __tablename__ = "outreach_queue"
    __table_args__ = (
        UniqueConstraint("lead_id", "channel", "step",
                         name="uq_queue_lead_channel_step"),
    )

    id = Column(Integer, primary_key=True)
    lead_id = Column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    channel = Column(pg_enum(Channel, "channel"), nullable=False,
                     default=Channel.email)
    track = Column(pg_enum(OutreachTrack, "outreach_track"), nullable=False,
                   default=OutreachTrack.both)
    step = Column(String, nullable=False, default="initial")
    subject = Column(Text)
    body = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="draft")
    error = Column(Text)
    scheduled_at = Column(DateTime(timezone=True), server_default=func.now())
    sent_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    lead = relationship("Lead", back_populates="queue")


class Touch(Base):
    __tablename__ = "touches"
    __table_args__ = (
        Index("idx_touches_lead", "lead_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    lead_id = Column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    channel = Column(pg_enum(Channel, "channel"), nullable=False)
    direction = Column(String, nullable=False)
    external_id = Column(Text)
    subject = Column(Text)
    body = Column(Text)
    intent = Column(pg_enum(ReplyIntent, "reply_intent"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    lead = relationship("Lead", back_populates="touches")


class ContentCalendar(Base):
    __tablename__ = "content_calendar"
    __table_args__ = (
        UniqueConstraint("channel", "platform_post_id",
                         name="uq_calendar_channel_post"),
    )

    id = Column(Integer, primary_key=True)
    product_id = Column(ForeignKey("products.id", ondelete="SET NULL"))
    kind = Column(pg_enum(ContentKind, "content_kind"), nullable=False)
    title = Column(String, nullable=False)
    hook = Column(Text)
    script = Column(Text)
    caption = Column(Text)
    hashtags = Column(ARRAY(Text), nullable=False, default=list)
    cta = Column(Text)
    status = Column(pg_enum(ContentStatus, "content_status"), nullable=False,
                   default=ContentStatus.idea)
    scheduled_at = Column(DateTime(timezone=True))
    published_at = Column(DateTime(timezone=True))
    platform_post_id = Column(Text)
    channel = Column(pg_enum(Channel, "channel"))
    learnings_used = Column(JSON, nullable=False, default=list)
    error = Column(Text)
    retries = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=_now)

    product = relationship("Product", back_populates="calendar")
    renders = relationship("Render", back_populates="calendar",
                           cascade="all, delete-orphan")
    snapshots = relationship("RetentionSnapshot", back_populates="calendar",
                             cascade="all, delete-orphan")


class Render(Base):
    __tablename__ = "renders"

    id = Column(Integer, primary_key=True)
    calendar_id = Column(ForeignKey("content_calendar.id", ondelete="CASCADE"),
                         nullable=False)
    aspect = Column(String, default="9:16")
    video_path = Column(Text)
    audio_path = Column(Text)
    caption_path = Column(Text)
    thumbnail_path = Column(Text)
    duration_s = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    calendar = relationship("ContentCalendar", back_populates="renders")


class RetentionSnapshot(Base):
    __tablename__ = "retention_snapshots"
    __table_args__ = (
        UniqueConstraint("calendar_id", "age_hours", "platform",
                         name="uq_snapshot_calendar_age_platform"),
    )

    id = Column(Integer, primary_key=True)
    calendar_id = Column(ForeignKey("content_calendar.id", ondelete="CASCADE"),
                         nullable=False)
    channel = Column(pg_enum(Channel, "channel"), nullable=False)
    age_hours = Column(Integer, nullable=False)
    platform = Column(String, nullable=False)
    metrics = Column(JSON, nullable=False, default=dict)
    dropoff_events = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    calendar = relationship("ContentCalendar", back_populates="snapshots")


class ContentLearning(Base):
    __tablename__ = "content_learnings"

    id = Column(Integer, primary_key=True)
    product_id = Column(ForeignKey("products.id", ondelete="CASCADE"))
    learning = Column(Text, nullable=False)
    evidence = Column(JSON, nullable=False, default=dict)
    strength = Column(Float, nullable=False, default=0.5)
    embedding = Column(Vector(1536))
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("channel", "external_key",
                         name="uq_conversation_channel_key"),
    )

    id = Column(Integer, primary_key=True)
    lead_id = Column(ForeignKey("leads.id", ondelete="SET NULL"))
    channel = Column(pg_enum(Channel, "channel"), nullable=False)
    external_key = Column(Text, nullable=False)
    subject = Column(Text)
    intent = Column(pg_enum(ReplyIntent, "reply_intent"))
    status = Column(String, nullable=False, default="open")
    last_activity = Column(DateTime(timezone=True), server_default=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("external_id", name="uq_messages_external"),
        Index("idx_messages_conv", "conversation_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    conversation_id = Column(ForeignKey("conversations.id", ondelete="CASCADE"),
                             nullable=False)
    direction = Column(String, nullable=False)
    external_id = Column(Text, nullable=False)
    sender = Column(Text)
    body = Column(Text, nullable=False)
    intent = Column(pg_enum(ReplyIntent, "reply_intent"))
    auto_generated = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ProcessedEvent(Base):
    __tablename__ = "processed_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_processed_event_id"),
    )

    id = Column(Integer, primary_key=True)
    event_id = Column(Text, nullable=False)
    source = Column(Text, nullable=False)
    payload_hash = Column(Text)
    processed_at = Column(DateTime(timezone=True), server_default=func.now())


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"
    __table_args__ = (
        UniqueConstraint("provider", "account_ref",
                         name="uq_oauth_provider_account"),
    )

    id = Column(Integer, primary_key=True)
    provider = Column(String, nullable=False)
    account_ref = Column(String, nullable=False, default="default")
    enc_token = Column(Text, nullable=False)   # Fernet( JSON ) — ciphertext only
    scopes = Column(ARRAY(Text), nullable=False, default=list)
    expires_at = Column(DateTime(timezone=True))
    refreshed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=_now)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String, primary_key=True)
    value = Column(JSON, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("idx_audit_created", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    actor = Column(String, nullable=False, default="system")
    action = Column(String, nullable=False)
    detail = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
