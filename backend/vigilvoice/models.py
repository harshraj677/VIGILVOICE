"""Database tables. The migrations are written by hand."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (REAL, BigInteger, CheckConstraint, Computed, ForeignKey,
                        ForeignKeyConstraint, Identity, Index, Integer, MetaData,
                        PrimaryKeyConstraint, Text, UniqueConstraint, func, text)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMES = {"pk": "%(table_name)s_pkey", "uq": "%(table_name)s_%(column_0_N_name)s_key",
         "fk": "%(table_name)s_%(column_0_name)s_fkey",
         "ck": "%(table_name)s_%(constraint_name)s_check",
         "ix": "%(table_name)s_%(column_0_N_name)s_idx"}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMES)
    type_annotation_map = {str: Text, uuid.UUID: UUID(as_uuid=True),
                           datetime: TIMESTAMP(timezone=True)}


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=func.gen_random_uuid())


class Officer(Base):
    __tablename__ = "officers"
    __table_args__ = (CheckConstraint(
        "role IN ('monitor','supervisor','auditor','admin')", name="role"),
        UniqueConstraint("id", "prison_id", name="officers_id_prison_key"))
    id: Mapped[uuid.UUID] = uuid_pk()
    staff_no: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]
    prison_id: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class Inmate(Base):
    __tablename__ = "inmates"
    __table_args__ = (UniqueConstraint("prison_id", "prisoner_no"),
                      UniqueConstraint("id", "prison_id"))
    id: Mapped[uuid.UUID] = uuid_pk()
    prison_id: Mapped[str]
    prisoner_no: Mapped[str]
    name: Mapped[str]
    preferred_lang: Mapped[str] = mapped_column(server_default=text("'kn'"))


class ApprovedContact(Base):
    __tablename__ = "approved_contacts"
    __table_args__ = (UniqueConstraint("inmate_id", "phone_e164"),
                      UniqueConstraint("id", "inmate_id"))
    id: Mapped[uuid.UUID] = uuid_pk()
    inmate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inmates.id"))
    phone_e164: Mapped[str]
    relation: Mapped[str]
    privileged: Mapped[bool] = mapped_column(server_default=text("false"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("officers.id"))
    verified_at: Mapped[datetime | None]


class Call(Base):
    __tablename__ = "calls"
    __table_args__ = (
        UniqueConstraint("id", "prison_id"),  # transcripts point at both
        CheckConstraint("source IN ('live','upload')", name="source"),
        CheckConstraint("status IN ('queued','live','transcribing','analysing',"
                        "'complete','partial','failed')", name="status"),
        CheckConstraint("NOT monitored OR authority_ref IS NOT NULL", name="monitored_authority"),
        CheckConstraint("monitored OR audio_key IS NULL", name="private_no_audio"),
        CheckConstraint("(status = 'failed') = (failed_at IS NOT NULL) AND "
                        "(status = 'failed') = (failure_reason IS NOT NULL)", name="failure"),
        Index(None, "prison_id", "started_at"),
        Index(None, "status"),
        CheckConstraint("(upload_key IS NULL) = (request_hash IS NULL)", name="upload_key"),
        # One call per idempotency key: a retry reuses it.
        Index("calls_upload_key_key", "prison_id", "upload_key", unique=True),
        Index(None, "prison_id", "audio_sha256"),
        # A call's inmate is in the same prison, and its contact is that inmate's.
        ForeignKeyConstraint(["inmate_id", "prison_id"], ["inmates.id", "inmates.prison_id"],
                             name="calls_inmate_prison_fkey"),
        ForeignKeyConstraint(["contact_id", "inmate_id"],
                             ["approved_contacts.id", "approved_contacts.inmate_id"],
                             name="calls_contact_inmate_fkey"),
        CheckConstraint("contact_id IS NULL OR inmate_id IS NOT NULL",
                        name="contact_needs_inmate"))
    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[str]
    prison_id: Mapped[str]
    inmate_id: Mapped[uuid.UUID | None]
    contact_id: Mapped[uuid.UUID | None]
    authority_ref: Mapped[str | None]
    notice_played_at: Mapped[datetime | None]
    monitored: Mapped[bool]
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    audio_key: Mapped[str | None]
    audio_sha256: Mapped[str | None]
    delete_after: Mapped[date | None]
    status: Mapped[str]
    failure_reason: Mapped[str | None]  # a short code, never content
    failed_at: Mapped[datetime | None]
    reprocess_requested_at: Mapped[datetime | None]  # by a supervisor (migration 0010)
    analysis_requested_at: Mapped[datetime | None]  # by an officer (migration 0017)
    upload_key: Mapped[uuid.UUID | None]  # the client's Idempotency-Key
    request_hash: Mapped[str | None]


class AuditLog(Base):
    __tablename__ = "audit_log"
    # No two entries follow the same one, so the chain cannot fork.
    __table_args__ = (Index("audit_log_prev_hash_key", "prev_hash", unique=True),)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor: Mapped[str]
    action: Mapped[str]
    object: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    prev_hash: Mapped[str]
    hash: Mapped[str] = mapped_column(unique=True)


class Transcript(Base):
    """One transcription run of a call. Checks and triggers are in migration 0003."""

    __tablename__ = "transcripts"
    __table_args__ = (
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="transcripts_call_fkey", ondelete="CASCADE"),
        UniqueConstraint("call_id", "version", name="transcripts_call_version_key"),
        UniqueConstraint("id", "prison_id", name="transcripts_id_prison_key"),
        Index("transcripts_current_key", "call_id", unique=True,
              postgresql_where=text("is_current")),
        Index("transcripts_open_key", "call_id", unique=True,
              postgresql_where=text("status IN ('pending','processing')")))
    id: Mapped[uuid.UUID] = uuid_pk()
    call_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    version: Mapped[int]
    is_current: Mapped[bool] = mapped_column(server_default=text("false"))
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    provider: Mapped[str]
    model_name: Mapped[str]
    audio_duration_ms: Mapped[int | None]
    full_text: Mapped[str | None]
    detected_languages: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]"))
    gaps: Mapped[list[dict[str, int]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    error_code: Mapped[str | None]
    failures: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processing_started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        ForeignKeyConstraint(["transcript_id", "prison_id"],
                             ["transcripts.id", "transcripts.prison_id"],
                             name="transcript_segments_transcript_fkey", ondelete="CASCADE"),
        UniqueConstraint("transcript_id", "segment_index", name="transcript_segments_index_key"),
        ForeignKeyConstraint(["stream_id", "prison_id"],
                             ["transcription_streams.id", "transcription_streams.prison_id"],
                             name="transcript_segments_stream_fkey"),
        UniqueConstraint("stream_id", "stream_seq", name="transcript_segments_stream_key"),
        UniqueConstraint("id", "prison_id", name="transcript_segments_id_prison_key"),
        Index("transcript_segments_time_idx", "transcript_id", "start_time_ms"),
        Index("transcript_segments_tsv_idx", "tsv", postgresql_using="gin"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    transcript_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    segment_index: Mapped[int]
    start_time_ms: Mapped[int]
    end_time_ms: Mapped[int]
    text: Mapped[str]
    lang: Mapped[str | None]
    channel: Mapped[str] = mapped_column(server_default=sql_text("'unknown'"))
    speaker_label: Mapped[str | None]
    provider_speaker: Mapped[str | None]
    part_index: Mapped[int]
    confidence: Mapped[float | None] = mapped_column(REAL)
    words: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Live lines: `estimated` when the provider gave no time and it was worked out.
    timing: Mapped[str] = mapped_column(server_default=sql_text("'provider'"))
    stream_id: Mapped[int | None] = mapped_column(BigInteger)
    stream_seq: Mapped[int | None]
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', text)", persisted=True), nullable=True,
        deferred=True)


class TranscriptionPart(Base):
    """One part of the audio and the paid requests made for it."""

    __tablename__ = "transcription_parts"
    __table_args__ = (PrimaryKeyConstraint("transcript_id", "part_index"),)
    transcript_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcripts.id", ondelete="CASCADE"))
    part_index: Mapped[int] = mapped_column(Integer)
    start_time_ms: Mapped[int]
    end_time_ms: Mapped[int]
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_until: Mapped[datetime | None]
    sent_at: Mapped[list[datetime]] = mapped_column(
        ARRAY(TIMESTAMP(timezone=True)), server_default=text("'{}'::timestamptz[]"))
    provider_request_id: Mapped[str | None]
    response: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    error_code: Mapped[str | None]


def _session_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["call_id", "prison_id"], ["live_sessions.call_id", "live_sessions.prison_id"],
        name=f"{table}_session_fkey", ondelete="CASCADE")


class LiveSession(Base):
    """One live call. Its ID is the call ID and the LiveKit room name."""

    __tablename__ = "live_sessions"
    __table_args__ = (
        UniqueConstraint("call_id", "prison_id", name="live_sessions_call_prison_key"),
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="live_sessions_call_fkey", ondelete="CASCADE"),
        ForeignKeyConstraint(["inmate_id", "prison_id"], ["inmates.id", "inmates.prison_id"],
                             name="live_sessions_inmate_fkey"),
        ForeignKeyConstraint(["created_by"], ["officers.id"],
                             name="live_sessions_created_by_fkey"),
        Index("live_sessions_open_inmate_key", "inmate_id", unique=True,
              postgresql_where=text("status IN ('waiting','ready','active')")),
        Index("live_sessions_prison_id_created_at_idx", "prison_id", "created_at"))
    call_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    prison_id: Mapped[str]
    inmate_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default=text("'waiting'"))
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    notice_inmate_at: Mapped[datetime | None]
    notice_outside_at: Mapped[datetime | None]
    capture_started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    end_reason: Mapped[str | None]
    transcription: Mapped[str] = mapped_column(server_default=text("'off'"))
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    ingest_starts: Mapped[int] = mapped_column(server_default=text("0"))
    capture_confirmed_at: Mapped[datetime | None]  # the worker is in the room
    missing_audio: Mapped[str] = mapped_column(server_default=text("''"))  # sides, by comma
    failure_code: Mapped[str | None]
    failed_at: Mapped[datetime | None]


class LiveParticipant(Base):
    __tablename__ = "live_participants"
    __table_args__ = (PrimaryKeyConstraint("call_id", "side"), _session_fk("live_participants"))
    call_id: Mapped[uuid.UUID]
    side: Mapped[str]
    prison_id: Mapped[str]
    connected: Mapped[bool] = mapped_column(server_default=text("false"))
    joins: Mapped[int] = mapped_column(server_default=text("0"))
    last_joined_at: Mapped[datetime | None]
    last_left_at: Mapped[datetime | None]


class LiveTrack(Base):
    """What was received from one audio track. No audio is stored."""

    __tablename__ = "live_tracks"
    __table_args__ = (_session_fk("live_tracks"), Index("live_tracks_call_id_idx", "call_id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    call_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    side: Mapped[str]
    track_sid: Mapped[str]
    started_ms: Mapped[int]
    ended_ms: Mapped[int | None]
    audio_ms: Mapped[int] = mapped_column(server_default=text("0"))
    invalid_frames: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LiveEvent(Base):
    """What dashboards are told. Segment text is looked up, not copied here."""

    __tablename__ = "live_events"
    __table_args__ = (_session_fk("live_events"),
                      Index("live_events_prison_id_seq_idx", "prison_id", "seq"),
                      Index("live_events_call_id_seq_idx", "call_id", "seq"))
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    prison_id: Mapped[str]
    call_id: Mapped[uuid.UUID | None]  # none: an alert or incident event
    type: Mapped[str]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LiveWorker(Base):
    __tablename__ = "live_workers"
    worker_id: Mapped[str] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    heartbeat_at: Mapped[datetime] = mapped_column(server_default=func.now())
    stopped_at: Mapped[datetime | None]


class LivePartial(Base):
    """The newest interim line of one side. It may still change."""

    __tablename__ = "live_partials"
    __table_args__ = (PrimaryKeyConstraint("call_id", "channel"), _session_fk("live_partials"),
                      {"prefixes": ["UNLOGGED"]})
    call_id: Mapped[uuid.UUID]
    channel: Mapped[str]
    prison_id: Mapped[str]
    start_ms: Mapped[int]
    text: Mapped[str]
    language: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_text("clock_timestamp()"))


class WsTicket(Base):
    __tablename__ = "ws_tickets"
    __table_args__ = (ForeignKeyConstraint(["officer_id"], ["officers.id"],
                                           name="ws_tickets_officer_fkey", ondelete="CASCADE"),)
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    officer_id: Mapped[uuid.UUID]
    expires_at: Mapped[datetime]


class OfficerCredential(Base):
    """A password hash. Set only by an operator; the API may change the lockout."""

    __tablename__ = "officer_credentials"
    __table_args__ = (
        ForeignKeyConstraint(["officer_id"], ["officers.id"],
                             name="officer_credentials_officer_fkey", ondelete="CASCADE"),
        CheckConstraint("password_hash LIKE 'scrypt$%'", name="hash"),
        CheckConstraint("failed_attempts >= 0", name="attempts"))
    officer_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    password_hash: Mapped[str]
    failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    locked_until: Mapped[datetime | None]
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OfficerSession(Base):
    """A signed-in browser. Only the SHA-256 of its token is kept."""

    __tablename__ = "officer_sessions"
    __table_args__ = (
        ForeignKeyConstraint(["officer_id"], ["officers.id"],
                             name="officer_sessions_officer_fkey", ondelete="CASCADE"),
        CheckConstraint("expires_at > created_at", name="expiry"),
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="hash"),
        Index("officer_sessions_officer_id_idx", "officer_id"))
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    officer_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]


class TranscriptionStream(Base):
    """One provider session for one side of a live call. Written before audio leaves."""

    __tablename__ = "transcription_streams"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="transcription_streams_id_prison_key"),
        _session_fk("transcription_streams"),
        Index("transcription_streams_call_id_idx", "call_id"),
        Index("transcription_streams_opened_at_idx", "opened_at"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    call_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    channel: Mapped[str]
    provider: Mapped[str]
    model_name: Mapped[str]
    provider_session_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default=sql_text("'open'"))
    opened_at: Mapped[datetime] = mapped_column(server_default=func.now())
    closed_at: Mapped[datetime | None]
    first_ms: Mapped[int]
    audio_ms: Mapped[int] = mapped_column(server_default=sql_text("0"))
    reserved_ms: Mapped[int]
    finals: Mapped[int] = mapped_column(server_default=sql_text("0"))
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    error_code: Mapped[str | None]


class DetectionJob(Base):
    """One analysis of a stretch of a monitored call's transcript (Module 3)."""

    __tablename__ = "detection_jobs"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="detection_jobs_id_prison_key"),
        UniqueConstraint("transcript_id", "kind", "last_index", "run",
                         name="detection_jobs_window_key"),
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="detection_jobs_call_fkey"),
        ForeignKeyConstraint(["transcript_id", "prison_id"],
                             ["transcripts.id", "transcripts.prison_id"],
                             name="detection_jobs_transcript_fkey"),
        Index("detection_jobs_due_idx", "next_attempt_at",
              postgresql_where=sql_text("status IN ('queued','running')")),
        Index("detection_jobs_call_id_idx", "call_id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    call_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    transcript_id: Mapped[uuid.UUID]
    kind: Mapped[str]  # live_window or full
    first_index: Mapped[int]
    last_index: Mapped[int]
    run: Mapped[int] = mapped_column(server_default=sql_text("1"))  # 2: asked for again
    status: Mapped[str] = mapped_column(server_default=sql_text("'queued'"))
    attempts: Mapped[int] = mapped_column(server_default=sql_text("0"))
    invalid_outputs: Mapped[int] = mapped_column(server_default=sql_text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_attempt_at: Mapped[datetime | None]
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    provider: Mapped[str]
    model_name: Mapped[str]
    prompt_version: Mapped[str]
    provider_request_id: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    findings: Mapped[int] = mapped_column(server_default=sql_text("0"))
    rejected: Mapped[int] = mapped_column(server_default=sql_text("0"))
    error_code: Mapped[str | None]
    summary: Mapped[str | None]  # of a finished transcript, in English, by the model
    limits: Mapped[str | None]  # what the model says cannot be relied on
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class Detection(Base):
    """A preliminary indicator for a person to review. Never proof."""

    __tablename__ = "detections"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="detections_id_prison_key"),
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="detections_call_fkey"),
        ForeignKeyConstraint(["transcript_id", "prison_id"],
                             ["transcripts.id", "transcripts.prison_id"],
                             name="detections_transcript_fkey"),
        ForeignKeyConstraint(["job_id", "prison_id"],
                             ["detection_jobs.id", "detection_jobs.prison_id"],
                             name="detections_job_fkey"),
        ForeignKeyConstraint(["last_job_id", "prison_id"],
                             ["detection_jobs.id", "detection_jobs.prison_id"],
                             name="detections_last_job_fkey"),
        ForeignKeyConstraint(["reviewed_by", "prison_id"], ["officers.id", "officers.prison_id"],
                             name="detections_reviewer_fkey"),
        Index("detections_prison_created_idx", "prison_id", "created_at"),
        Index("detections_call_id_idx", "call_id"))
    id: Mapped[uuid.UUID] = uuid_pk()
    call_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    transcript_id: Mapped[uuid.UUID]
    job_id: Mapped[int] = mapped_column(BigInteger)
    last_job_id: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str]
    severity: Mapped[str]
    specificity: Mapped[str]
    immediacy: Mapped[str]
    certainty: Mapped[str]
    explanation: Mapped[str]
    innocent_reading: Mapped[str]
    # None: found before migration 0017, or the model did not say.
    explicitness: Mapped[str | None]
    target: Mapped[str | None]  # words that a line really says
    time_reference: Mapped[str | None]  # words that a line really says
    uncertainty: Mapped[str | None]
    review_steps: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]"))
    start_ms: Mapped[int]
    end_ms: Mapped[int]
    channels: Mapped[list[str]] = mapped_column(ARRAY(Text))
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text))
    incomplete: Mapped[bool]
    times_seen: Mapped[int] = mapped_column(server_default=sql_text("1"))
    provider: Mapped[str]
    model_name: Mapped[str]
    prompt_version: Mapped[str]
    details: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True))  # null in findings made before migration 0013
    status: Mapped[str] = mapped_column(server_default=sql_text("'pending_review'"))
    review_outcome: Mapped[str | None]
    reviewed_by: Mapped[uuid.UUID | None]
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DetectionEvidence(Base):
    """A quote, checked against the stored final line it came from."""

    __tablename__ = "detection_evidence"
    __table_args__ = (
        UniqueConstraint("detection_id", "segment_id", "quote",
                         name="detection_evidence_quote_key"),
        ForeignKeyConstraint(["detection_id", "prison_id"],
                             ["detections.id", "detections.prison_id"],
                             name="detection_evidence_detection_fkey"),
        ForeignKeyConstraint(["segment_id", "prison_id"],
                             ["transcript_segments.id", "transcript_segments.prison_id"],
                             name="detection_evidence_segment_fkey"),
        ForeignKeyConstraint(["job_id", "prison_id"],
                             ["detection_jobs.id", "detection_jobs.prison_id"],
                             name="detection_evidence_job_fkey"),
        Index("detection_evidence_detection_id_idx", "detection_id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    detection_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    segment_id: Mapped[int] = mapped_column(BigInteger)
    job_id: Mapped[int] = mapped_column(BigInteger)
    quote: Mapped[str]
    channel: Mapped[str]
    start_ms: Mapped[int]
    end_ms: Mapped[int]
    lang: Mapped[str | None]
    timing: Mapped[str]  # word: the time of the quote itself. Otherwise of its whole line
    translation: Mapped[str | None]
    translation_unsure: Mapped[bool] = mapped_column(server_default=sql_text("false"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ReportTranslation(Base):
    """A call's report in another language (migration 0018). The report itself stays as it is."""

    __tablename__ = "report_translations"
    __table_args__ = (
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="report_translations_call_fkey"),)
    call_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(primary_key=True)
    prison_id: Mapped[str]
    # By a hash of the words translated: {"text": ..., "unsure": ...}
    texts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # By the same hash, why a translation did not pass our checks.
    refused: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    requested_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default=sql_text("0"))  # since the last end
    requests: Mapped[int] = mapped_column(server_default=sql_text("0"))  # to the provider, ever
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_request_at: Mapped[datetime | None]
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    model_name: Mapped[str | None]
    prompt_version: Mapped[str | None]
    input_tokens: Mapped[int] = mapped_column(server_default=sql_text("0"))
    output_tokens: Mapped[int] = mapped_column(server_default=sql_text("0"))


class VoiceEmotions(Base):
    """How the voice sounded in each line of a transcript (migration 0019). Never a finding."""

    __tablename__ = "voice_emotions"
    __table_args__ = (
        ForeignKeyConstraint(["transcript_id", "prison_id"],
                             ["transcripts.id", "transcripts.prison_id"],
                             name="voice_emotions_transcript_fkey", ondelete="CASCADE"),)
    transcript_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    prison_id: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=sql_text("'queued'"))
    # By the ID of the line: see emotion.py.
    lines: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    model_name: Mapped[str | None]
    error_code: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(server_default=sql_text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


def _officer_fk(table: str, column: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint([column, "prison_id"], ["officers.id", "officers.prison_id"],
                                name=f"{table}_{column}_fkey")


class Alert(Base):
    """Asks a person to look at one finding, or one help request. Never proof.
    Checks, triggers and policies are in migration 0008."""

    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="alerts_id_prison_key"),
        UniqueConstraint("detection_id", name="alerts_detection_key"),
        UniqueConstraint("prison_id", "source_event_id", name="alerts_source_event_key"),
        ForeignKeyConstraint(["detection_id", "prison_id"],
                             ["detections.id", "detections.prison_id"],
                             name="alerts_detection_fkey"),
        ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                             name="alerts_call_fkey"),
        _officer_fk("alerts", "assigned_to"), _officer_fk("alerts", "closed_by"),
        Index("alerts_prison_created_idx", "prison_id", "created_at"),
        Index("alerts_prison_status_idx", "prison_id", "status"),
        Index("alerts_assigned_to_idx", "assigned_to"),
        Index("alerts_call_id_idx", "call_id"))
    id: Mapped[uuid.UUID] = uuid_pk()
    prison_id: Mapped[str]
    source: Mapped[str]  # ai or help_button
    detection_id: Mapped[uuid.UUID | None]
    source_event_id: Mapped[uuid.UUID | None]  # one press of a help button
    call_id: Mapped[uuid.UUID]
    category: Mapped[str]
    severity: Mapped[str]
    start_ms: Mapped[int | None]
    end_ms: Mapped[int | None]
    source_at: Mapped[datetime]  # when the finding was made, or help was asked for
    status: Mapped[str] = mapped_column(server_default=sql_text("'open'"))
    assigned_to: Mapped[uuid.UUID | None]
    assigned_at: Mapped[datetime | None]
    acknowledged_at: Mapped[datetime | None]
    review_started_at: Mapped[datetime | None]
    escalated_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[uuid.UUID | None]
    assessment: Mapped[str | None]
    closure_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AlertHistory(Base):
    """Append-only: the app roles may add rows, never change them."""

    __tablename__ = "alert_history"
    __table_args__ = (
        ForeignKeyConstraint(["alert_id", "prison_id"], ["alerts.id", "alerts.prison_id"],
                             name="alert_history_alert_id_fkey"),
        _officer_fk("alert_history", "officer_id"),
        Index("alert_history_alert_id_idx", "alert_id", "id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    alert_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    actor: Mapped[str]
    officer_id: Mapped[uuid.UUID | None]  # none: the system acted
    action: Mapped[str]
    from_status: Mapped[str | None]
    to_status: Mapped[str | None]
    note: Mapped[str | None]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Incident(Base):
    """Opened by an officer from alerts a person has already taken up."""

    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="incidents_id_prison_key"),
        _officer_fk("incidents", "assigned_to"), _officer_fk("incidents", "created_by"),
        Index("incidents_prison_created_idx", "prison_id", "created_at"),
        Index("incidents_prison_status_idx", "prison_id", "status"),
        Index("incidents_assigned_to_idx", "assigned_to"))
    id: Mapped[uuid.UUID] = uuid_pk()
    prison_id: Mapped[str]
    title: Mapped[str]
    description: Mapped[str]
    category: Mapped[str]
    severity: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=sql_text("'open'"))
    assigned_to: Mapped[uuid.UUID]
    created_by: Mapped[uuid.UUID]
    closure_reason: Mapped[str | None]
    resolved_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class IncidentAlert(Base):
    __tablename__ = "incident_alerts"
    __table_args__ = (
        PrimaryKeyConstraint("incident_id", "alert_id"),
        ForeignKeyConstraint(["incident_id", "prison_id"],
                             ["incidents.id", "incidents.prison_id"],
                             name="incident_alerts_incident_fkey"),
        ForeignKeyConstraint(["alert_id", "prison_id"], ["alerts.id", "alerts.prison_id"],
                             name="incident_alerts_alert_fkey"),
        _officer_fk("incident_alerts", "linked_by"),
        Index("incident_alerts_alert_id_idx", "alert_id"))
    incident_id: Mapped[uuid.UUID]
    alert_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    linked_by: Mapped[uuid.UUID]
    linked_at: Mapped[datetime] = mapped_column(server_default=func.now())


class IncidentHistory(Base):
    __tablename__ = "incident_history"
    __table_args__ = (
        ForeignKeyConstraint(["incident_id", "prison_id"],
                             ["incidents.id", "incidents.prison_id"],
                             name="incident_history_incident_id_fkey"),
        _officer_fk("incident_history", "officer_id"),
        Index("incident_history_incident_id_idx", "incident_id", "id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    incident_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    actor: Mapped[str]
    officer_id: Mapped[uuid.UUID | None]
    action: Mapped[str]
    from_status: Mapped[str | None]
    to_status: Mapped[str | None]
    note: Mapped[str | None]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CodeWord(Base):
    """A phrase that this prison's officers know to be used as code: see code_words.py."""

    __tablename__ = "code_words"
    __table_args__ = (
        UniqueConstraint("id", "prison_id", name="code_words_id_prison_key"),
        UniqueConstraint("prison_id", "phrase_key", name="code_words_phrase_key"),
        _officer_fk("code_words", "created_by"), _officer_fk("code_words", "updated_by"))
    id: Mapped[uuid.UUID] = uuid_pk()
    prison_id: Mapped[str]
    phrase: Mapped[str]
    phrase_key: Mapped[str]  # as `norm` writes it: one entry for each phrase
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    language: Mapped[str]
    meaning: Mapped[str]
    severity: Mapped[str] = mapped_column(server_default=text("'medium'"))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_by: Mapped[uuid.UUID]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CodeWordHistory(Base):
    __tablename__ = "code_word_history"
    __table_args__ = (
        ForeignKeyConstraint(["code_word_id", "prison_id"],
                             ["code_words.id", "code_words.prison_id"],
                             name="code_word_history_word_fkey"),
        ForeignKeyConstraint(["officer_id", "prison_id"], ["officers.id", "officers.prison_id"],
                             name="code_word_history_officer_fkey"),
        Index("code_word_history_word_idx", "code_word_id", "id"))
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code_word_id: Mapped[uuid.UUID]
    prison_id: Mapped[str]
    officer_id: Mapped[uuid.UUID]
    action: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LiveSideStatus(Base):
    """What the live worker receives from one side. Counters and times, no sound or words."""

    __tablename__ = "live_side_status"
    __table_args__ = (PrimaryKeyConstraint("call_id", "side"), _session_fk("live_side_status"))
    call_id: Mapped[uuid.UUID]
    side: Mapped[str]
    prison_id: Mapped[str]
    frames: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    audio_ms: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    discarded_frames: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    untranscribed_ms: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    waiting_ms: Mapped[int] = mapped_column(server_default=text("0"))
    last_audio_at: Mapped[datetime | None]
    last_sound_at: Mapped[datetime | None]
    provider_state: Mapped[str]
    provider_reason: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_text("clock_timestamp()"))
