"""Provider sessions for live transcription, and where each live line came from.

A row in transcription_streams is written before any audio of a call leaves for
a provider. Its trigger refuses the row unless the call may be transcribed now.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID

revision = "0006"
down_revision = "0005"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def upgrade() -> None:
    t = "transcription_streams"
    op.create_table(
        t,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        sa.Column("call_id", UUID, nullable=False),
        sa.Column("prison_id", sa.Text, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("model_name", sa.Text, nullable=False),
        sa.Column("provider_session_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'open'")),
        sa.Column("opened_at", TIME, nullable=False, server_default=sa.text("now()")),
        sa.Column("closed_at", TIME),
        sa.Column("first_ms", sa.Integer, nullable=False),
        sa.Column("audio_ms", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("reserved_ms", sa.Integer, nullable=False),
        sa.Column("finals", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("input_tokens", sa.Integer),
        sa.Column("output_tokens", sa.Integer),
        sa.Column("error_code", sa.Text),
        sa.PrimaryKeyConstraint("id", name="transcription_streams_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="transcription_streams_id_prison_key"),
        sa.ForeignKeyConstraint(
            ["call_id", "prison_id"], ["live_sessions.call_id", "live_sessions.prison_id"],
            name="transcription_streams_session_fkey", ondelete="CASCADE"),
        check(t, "channel", "channel IN ('inmate','outside')"),
        check(t, "status", "status IN ('open','closed','failed')"),
        check(t, "closed", "(status = 'open') = (closed_at IS NULL)"),
        check(t, "failed", "(status = 'failed') = (error_code IS NOT NULL)"),
        check(t, "audio", "first_ms >= 0 AND audio_ms >= 0 AND finals >= 0"),
        check(t, "budget", "audio_ms <= reserved_ms"))
    op.create_index("transcription_streams_call_id_idx", t, ["call_id"])
    op.create_index("transcription_streams_opened_at_idx", t, ["opened_at"])

    op.execute(f"""
        CREATE FUNCTION transcription_streams_gate() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NOT EXISTS (
              SELECT 1 FROM live_sessions l JOIN calls c ON c.id = l.call_id
              WHERE l.call_id = NEW.call_id AND c.monitored AND l.status = 'active'
                AND l.notice_inmate_at IS NOT NULL AND l.notice_outside_at IS NOT NULL
                AND l.capture_confirmed_at IS NOT NULL AND l.failure_code IS NULL) THEN
            RAISE EXCEPTION 'this call may not be transcribed now'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute(f"CREATE TRIGGER transcription_streams_gate BEFORE INSERT ON {t} "
               "FOR EACH ROW EXECUTE FUNCTION transcription_streams_gate()")

    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {t}_api_own_prison ON {t} FOR SELECT TO {API} USING ({OWN})")
    op.execute(f"CREATE POLICY {t}_worker_all ON {t} TO {WORKER} USING (true) WITH CHECK (true)")
    op.execute(f"GRANT SELECT ON {t} TO {API}")
    op.execute(f"GRANT SELECT, INSERT ON {t} TO {WORKER}")
    op.execute("GRANT UPDATE (provider_session_id, status, closed_at, audio_ms, reserved_ms, "
               f"finals, input_tokens, output_tokens, error_code) ON {t} TO {WORKER}")

    s = "transcript_segments"
    op.add_column(s, sa.Column("timing", sa.Text, nullable=False,
                               server_default=sa.text("'provider'")))
    op.add_column(s, sa.Column("stream_id", sa.BigInteger))
    op.add_column(s, sa.Column("stream_seq", sa.Integer))
    op.create_check_constraint(op.f("transcript_segments_timing_check"), s,
                               "timing IN ('provider','estimated')")
    op.create_check_constraint(op.f("transcript_segments_stream_check"), s,
                               "(stream_id IS NULL) = (stream_seq IS NULL)")
    op.create_foreign_key("transcript_segments_stream_fkey", s, t,
                          ["stream_id", "prison_id"], ["id", "prison_id"])
    # A line from a provider session is stored once, however often it is written.
    op.create_unique_constraint("transcript_segments_stream_key", s, ["stream_id", "stream_seq"])


def downgrade() -> None:
    """Refuses to lose the record of what was sent to a provider."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM transcription_streams LIMIT 1")):
        raise RuntimeError("Cannot downgrade: audio has been sent for live transcription. "
                           "Nothing was changed.")
    s = "transcript_segments"
    op.drop_constraint("transcript_segments_stream_key", s)
    op.drop_constraint("transcript_segments_stream_fkey", s)
    op.drop_constraint(op.f("transcript_segments_stream_check"), s)
    op.drop_constraint(op.f("transcript_segments_timing_check"), s)
    for column in ("stream_seq", "stream_id", "timing"):
        op.drop_column(s, column)
    op.drop_table("transcription_streams")
    op.execute("DROP FUNCTION transcription_streams_gate()")
