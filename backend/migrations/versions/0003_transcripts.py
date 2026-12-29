"""Transcripts, their segments, and the paid requests behind them.

Design: docs/TRANSCRIPT_STORAGE_DESIGN.md. Only adds things. No existing row,
column, grant or policy changes.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, TSVECTOR, UUID

revision = "0003"
down_revision = "0002"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
FINISHED = "('completed','partial','failed')"


def col(name: str, kind: Any = sa.Text, *args: Any, null: bool = False,
        default: str | None = None) -> sa.Column[Any]:
    return sa.Column(name, kind, *args, nullable=null,
                     server_default=sa.text(default) if default else None)


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def upgrade() -> None:
    op.create_unique_constraint("calls_id_prison_id_key", "calls", ["id", "prison_id"])
    t = "transcripts"
    op.create_table(
        t,
        col("id", UUID, default="gen_random_uuid()"),
        col("call_id", UUID), col("prison_id"), col("version", sa.Integer),
        col("is_current", sa.Boolean, default="false"),
        col("status", default="'pending'"), col("provider"), col("model_name"),
        col("audio_duration_ms", sa.Integer, null=True), col("full_text", null=True),
        col("detected_languages", ARRAY(sa.Text), default="'{}'::text[]"),
        col("gaps", JSONB, default="'[]'::jsonb"), col("error_code", null=True),
        col("failures", sa.Integer, default="0"),
        col("next_attempt_at", TIME, default="now()"),
        col("processing_started_at", TIME, null=True), col("completed_at", TIME, null=True),
        col("created_at", TIME, default="now()"), col("updated_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="transcripts_pkey"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name="transcripts_call_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("call_id", "version", name="transcripts_call_version_key"),
        sa.UniqueConstraint("id", "prison_id", name="transcripts_id_prison_key"),
        check(t, "version", "version >= 1"),
        check(t, "status", "status IN ('pending','processing','completed','partial','failed')"),
        check(t, "duration", "audio_duration_ms > 0"),
        check(t, "failures", "failures >= 0"),
        check(t, "current", "NOT is_current OR status IN ('completed','partial')"),
        check(t, "text", "(status IN ('completed','partial')) = (full_text IS NOT NULL)"),
        check(t, "done", f"(status IN {FINISHED}) = (completed_at IS NOT NULL)"),
        check(t, "error", "status <> 'failed' OR error_code IS NOT NULL"))
    op.create_index("transcripts_current_key", t, ["call_id"], unique=True,
                    postgresql_where=sa.text("is_current"))
    op.create_index("transcripts_open_key", t, ["call_id"], unique=True,
                    postgresql_where=sa.text("status IN ('pending','processing')"))

    s = "transcript_segments"
    op.create_table(
        s,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("transcript_id", UUID), col("prison_id"), col("segment_index", sa.Integer),
        col("start_time_ms", sa.Integer), col("end_time_ms", sa.Integer), col("text"),
        col("lang", null=True), col("channel", default="'unknown'"),
        col("speaker_label", null=True), col("provider_speaker", null=True),
        col("part_index", sa.Integer), col("confidence", sa.REAL, null=True),
        col("words", JSONB), col("created_at", TIME, default="now()"),
        sa.Column("tsv", TSVECTOR, sa.Computed("to_tsvector('simple', text)", persisted=True)),
        sa.PrimaryKeyConstraint("id", name="transcript_segments_pkey"),
        sa.ForeignKeyConstraint(["transcript_id", "prison_id"],
                                ["transcripts.id", "transcripts.prison_id"],
                                name="transcript_segments_transcript_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("transcript_id", "segment_index",
                            name="transcript_segments_index_key"),
        check(s, "index", "segment_index >= 0"), check(s, "start", "start_time_ms >= 0"),
        check(s, "order", "end_time_ms >= start_time_ms"), check(s, "words_said", "btrim(text) <> ''"),
        check(s, "channel", "channel IN ('inmate','outside','unknown')"),
        check(s, "part", "part_index >= 0"), check(s, "confidence", "confidence BETWEEN 0 AND 1"))
    op.create_index("transcript_segments_time_idx", s, ["transcript_id", "start_time_ms"])
    op.create_index("transcript_segments_tsv_idx", s, ["tsv"], postgresql_using="gin")

    p = "transcription_parts"
    op.create_table(
        p,
        col("transcript_id", UUID), col("part_index", sa.Integer),
        col("start_time_ms", sa.Integer), col("end_time_ms", sa.Integer),
        col("status", default="'pending'"), col("attempts", sa.Integer, default="0"),
        col("next_attempt_at", TIME, default="now()"), col("lease_until", TIME, null=True),
        col("sent_at", ARRAY(TIME), default="'{}'::timestamptz[]"),
        col("provider_request_id", null=True), col("response", JSONB, null=True),
        col("error_code", null=True),
        sa.PrimaryKeyConstraint("transcript_id", "part_index", name="transcription_parts_pkey"),
        sa.ForeignKeyConstraint(["transcript_id"], ["transcripts.id"], ondelete="CASCADE",
                                name="transcription_parts_transcript_id_fkey"),
        check(p, "index", "part_index >= 0"), check(p, "start", "start_time_ms >= 0"),
        check(p, "order", "end_time_ms > start_time_ms"),
        check(p, "status", "status IN ('pending','sending','done','failed')"),
        check(p, "attempts", "attempts >= 0"),
        check(p, "lease", "(status = 'sending') = (lease_until IS NOT NULL)"))

    op.execute(f"""
        CREATE FUNCTION transcripts_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NOT (SELECT monitored FROM calls WHERE id = NEW.call_id) THEN
              RAISE EXCEPTION 'a call that is not monitored has no transcript';
            END IF;
          ELSIF OLD.status IN {FINISHED}
                AND to_jsonb(NEW) - '{{is_current,updated_at}}'::text[]
                    IS DISTINCT FROM to_jsonb(OLD) - '{{is_current,updated_at}}'::text[] THEN
            RAISE EXCEPTION 'a finished transcript cannot be changed';
          END IF;
          NEW.updated_at := now();
          RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER transcripts_guard BEFORE INSERT OR UPDATE ON transcripts "
               "FOR EACH ROW EXECUTE FUNCTION transcripts_guard()")
    op.execute("""
        CREATE FUNCTION segments_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF (SELECT status FROM transcripts WHERE id = NEW.transcript_id) <> 'processing' THEN
            RAISE EXCEPTION 'segments are added only while processing';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER segments_guard BEFORE INSERT ON transcript_segments "
               "FOR EACH ROW EXECUTE FUNCTION segments_guard()")

    for table, name in ((t, "transcripts"), (s, "segments"), (p, "parts")):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {name}_worker_all ON {table} TO vigilvoice_worker "
                   "USING (true) WITH CHECK (true)")
    op.execute(f"CREATE POLICY transcripts_api_own_prison ON {t} FOR SELECT TO vigilvoice_api "
               f"USING ({OWN})")
    op.execute(f"CREATE POLICY segments_api_own_prison ON {s} FOR SELECT TO vigilvoice_api "
               f"USING ({OWN})")

    op.execute(f"GRANT SELECT ON {t}, {s} TO vigilvoice_api")
    op.execute(f"GRANT SELECT, INSERT ON {t}, {s}, {p} TO vigilvoice_worker")
    op.execute("GRANT UPDATE (status, is_current, audio_duration_ms, full_text, "
               "detected_languages, gaps, error_code, failures, next_attempt_at, "
               f"processing_started_at, completed_at) ON {t} TO vigilvoice_worker")
    op.execute("GRANT UPDATE (status, attempts, next_attempt_at, lease_until, sent_at, "
               f"provider_request_id, response, error_code) ON {p} TO vigilvoice_worker")


def downgrade() -> None:
    """Refuses to destroy transcripts. They are evidence and paid work."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM transcripts LIMIT 1")):
        raise RuntimeError("Cannot downgrade: there are transcripts. Nothing was changed.")
    for table in ("transcription_parts", "transcript_segments", "transcripts"):
        op.drop_table(table)
    op.execute("DROP FUNCTION segments_guard()")
    op.execute("DROP FUNCTION transcripts_guard()")
    op.drop_constraint("calls_id_prison_id_key", "calls")
