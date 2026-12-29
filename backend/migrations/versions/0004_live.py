"""Live sessions, participants, audio tracks and events (Module 2).

Also lets the API read inmates and approved contacts for the call gate, behind
new row-level security. Live transcripts use the tables of 0003.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0004"
down_revision = "0003"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"
APP = f"{API}, {WORKER}"


def col(name: str, kind: Any = sa.Text, null: bool = False,
        default: str | None = None) -> sa.Column[Any]:
    return sa.Column(name, kind, nullable=null,
                     server_default=sa.text(default) if default else None)


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def session_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["call_id", "prison_id"], ["live_sessions.call_id", "live_sessions.prison_id"],
        name=f"{table}_session_fkey", ondelete="CASCADE")


def upgrade() -> None:
    s = "live_sessions"
    op.create_table(
        s,
        col("call_id", UUID), col("prison_id"), col("inmate_id", UUID),
        col("status", default="'waiting'"), col("created_by", UUID),
        col("created_at", TIME, default="now()"), col("expires_at", TIME),
        col("notice_inmate_at", TIME, null=True), col("notice_outside_at", TIME, null=True),
        col("capture_started_at", TIME, null=True), col("ended_at", TIME, null=True),
        col("end_reason", null=True), col("transcription", default="'off'"),
        col("lease_owner", null=True), col("lease_until", TIME, null=True),
        col("ingest_starts", sa.Integer, default="0"),
        sa.PrimaryKeyConstraint("call_id", name="live_sessions_pkey"),
        sa.UniqueConstraint("call_id", "prison_id", name="live_sessions_call_prison_key"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name="live_sessions_call_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inmate_id", "prison_id"],
                                ["inmates.id", "inmates.prison_id"],
                                name="live_sessions_inmate_fkey"),
        sa.ForeignKeyConstraint(["created_by"], ["officers.id"],
                                name="live_sessions_created_by_fkey"),
        check(s, "status", "status IN ('waiting','ready','active','ending','ended')"),
        check(s, "ended", "(status = 'ended') = (ended_at IS NOT NULL)"),
        check(s, "transcription", "transcription IN ('off','ok','degraded','down')"))
    # A prisoner is on one call at a time.
    op.create_index("live_sessions_open_inmate_key", s, ["inmate_id"], unique=True,
                    postgresql_where=sa.text("status <> 'ended'"))
    op.create_index("live_sessions_prison_id_created_at_idx", s, ["prison_id", "created_at"])

    p = "live_participants"
    op.create_table(
        p,
        col("call_id", UUID), col("side"), col("prison_id"),
        col("connected", sa.Boolean, default="false"), col("joins", sa.Integer, default="0"),
        col("last_joined_at", TIME, null=True), col("last_left_at", TIME, null=True),
        sa.PrimaryKeyConstraint("call_id", "side", name="live_participants_pkey"),
        session_fk(p), check(p, "side", "side IN ('inmate','outside')"))

    t = "live_tracks"
    op.create_table(
        t,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("call_id", UUID), col("prison_id"), col("side"), col("track_sid"),
        col("started_ms", sa.Integer), col("ended_ms", sa.Integer, null=True),
        col("audio_ms", sa.Integer, default="0"), col("invalid_frames", sa.Integer, default="0"),
        col("created_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="live_tracks_pkey"),
        session_fk(t), check(t, "side", "side IN ('inmate','outside')"),
        check(t, "start", "started_ms >= 0"))
    op.create_index("live_tracks_call_id_idx", t, ["call_id"])

    e = "live_events"
    op.create_table(
        e,
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("prison_id"), col("call_id", UUID), col("type"),
        col("payload", JSONB, default="'{}'::jsonb"), col("created_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("seq", name="live_events_pkey"),
        session_fk(e),
        check(e, "type", "type IN ('session.started','session.participant_joined',"
              "'session.participant_left','session.status_changed','session.ended',"
              "'session.error','transcript.final','transcript.gap')"))
    op.create_index("live_events_prison_id_seq_idx", e, ["prison_id", "seq"])
    op.create_index("live_events_call_id_seq_idx", e, ["call_id", "seq"])

    for table in (s, p, t, e):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_api_own_prison ON {table} TO {API} "
                   f"USING ({OWN}) WITH CHECK ({OWN})")
        op.execute(f"CREATE POLICY {table}_worker_all ON {table} TO {WORKER} "
                   "USING (true) WITH CHECK (true)")

    op.execute(f"GRANT SELECT, INSERT ON {s} TO {API}")
    op.execute("GRANT UPDATE (status, notice_inmate_at, notice_outside_at, ended_at, "
               f"end_reason) ON {s} TO {API}")
    op.execute(f"GRANT SELECT ON {s} TO {WORKER}")
    op.execute("GRANT UPDATE (status, capture_started_at, ended_at, end_reason, transcription, "
               f"lease_owner, lease_until, ingest_starts) ON {s} TO {WORKER}")
    op.execute(f"GRANT SELECT ON {p}, {t} TO {API}")
    op.execute(f"GRANT SELECT, INSERT ON {p}, {t} TO {WORKER}")
    op.execute(f"GRANT UPDATE (connected, joins, last_joined_at, last_left_at) ON {p} TO {WORKER}")
    op.execute(f"GRANT UPDATE (ended_ms, audio_ms, invalid_frames) ON {t} TO {WORKER}")
    op.execute(f"GRANT SELECT ON {e} TO {APP}")
    op.execute(f"GRANT INSERT (prison_id, call_id, type, payload) ON {e} TO {APP}")
    op.execute(f"GRANT UPDATE (notice_played_at, ended_at) ON calls TO {API}")
    op.execute(f"GRANT UPDATE (ended_at) ON calls TO {WORKER}")

    # The call gate reads these, one prison at a time.
    op.execute("ALTER TABLE inmates ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE approved_contacts ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY inmates_api_own_prison ON inmates FOR SELECT TO {API} "
               f"USING ({OWN})")
    op.execute("CREATE POLICY approved_contacts_api_own_prison ON approved_contacts "
               f"FOR SELECT TO {API} USING "
               "(EXISTS (SELECT 1 FROM inmates i WHERE i.id = inmate_id))")
    op.execute(f"GRANT SELECT ON inmates, approved_contacts TO {API}")


def downgrade() -> None:
    """Refuses to destroy the record of live calls."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM live_sessions LIMIT 1")):
        raise RuntimeError("Cannot downgrade: there are live sessions. Nothing was changed.")
    op.execute(f"REVOKE SELECT ON inmates, approved_contacts FROM {API}")
    op.execute("DROP POLICY approved_contacts_api_own_prison ON approved_contacts")
    op.execute("DROP POLICY inmates_api_own_prison ON inmates")
    op.execute("ALTER TABLE approved_contacts DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE inmates DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE UPDATE (notice_played_at, ended_at) ON calls FROM {API}")
    op.execute(f"REVOKE UPDATE (ended_at) ON calls FROM {WORKER}")
    for table in ("live_events", "live_tracks", "live_participants", "live_sessions"):
        op.drop_table(table)
