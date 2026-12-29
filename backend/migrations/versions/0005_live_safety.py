"""Safe interim text, WebSocket tickets, worker heartbeats and capture failure.

Interim text moves from NOTIFY, which any login could read or send, to a table
behind row-level security that only the worker writes.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID

revision = "0005"
down_revision = "0004"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"
OPEN_INDEX = "live_sessions_open_inmate_key"


def open_index(condition: str) -> None:
    op.drop_index(OPEN_INDEX, "live_sessions")
    op.create_index(OPEN_INDEX, "live_sessions", ["inmate_id"], unique=True,
                    postgresql_where=sa.text(condition))


def upgrade() -> None:
    s = "live_sessions"
    op.add_column(s, sa.Column("capture_confirmed_at", TIME))
    op.add_column(s, sa.Column("missing_audio", sa.Text, nullable=False,
                               server_default=sa.text("''")))
    op.add_column(s, sa.Column("failure_code", sa.Text))
    op.add_column(s, sa.Column("failed_at", TIME))
    op.create_check_constraint(op.f("live_sessions_failure_check"), s,
                               "(failure_code IS NULL) = (failed_at IS NULL)")
    # A call that is ending has no room, so it no longer occupies the inmate.
    open_index("status IN ('waiting','ready','active')")
    op.execute(f"GRANT UPDATE (failure_code, failed_at) ON {s} TO {API}")
    op.execute("GRANT UPDATE (capture_confirmed_at, missing_audio, failure_code, failed_at) "
               f"ON {s} TO {WORKER}")

    w = "live_workers"
    op.create_table(
        w,
        sa.Column("worker_id", sa.Text, nullable=False),
        sa.Column("started_at", TIME, nullable=False, server_default=sa.text("now()")),
        sa.Column("heartbeat_at", TIME, nullable=False, server_default=sa.text("now()")),
        sa.Column("stopped_at", TIME),
        sa.PrimaryKeyConstraint("worker_id", name="live_workers_pkey"))
    op.execute(f"GRANT SELECT ON {w} TO {API}")
    op.execute(f"GRANT SELECT, INSERT ON {w} TO {WORKER}")
    op.execute(f"GRANT UPDATE (heartbeat_at, stopped_at) ON {w} TO {WORKER}")

    p = "live_partials"  # the newest interim line of each side; never in the WAL
    op.create_table(
        p,
        sa.Column("call_id", UUID, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("prison_id", sa.Text, nullable=False),
        sa.Column("start_ms", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("updated_at", TIME, nullable=False,
                  server_default=sa.text("clock_timestamp()")),
        sa.PrimaryKeyConstraint("call_id", "channel", name="live_partials_pkey"),
        sa.ForeignKeyConstraint(
            ["call_id", "prison_id"], ["live_sessions.call_id", "live_sessions.prison_id"],
            name="live_partials_session_fkey", ondelete="CASCADE"),
        sa.CheckConstraint("channel IN ('inmate','outside')",
                           name=op.f("live_partials_channel_check")),
        sa.CheckConstraint("start_ms >= 0 AND length(text) <= 1000",
                           name=op.f("live_partials_size_check")),
        prefixes=["UNLOGGED"])
    op.execute(f"ALTER TABLE {p} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {p}_api_own_prison ON {p} FOR SELECT TO {API} USING ({OWN})")
    op.execute(f"CREATE POLICY {p}_worker_all ON {p} TO {WORKER} USING (true) WITH CHECK (true)")
    op.execute(f"GRANT SELECT ON {p} TO {API}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {p} TO {WORKER}")
    op.execute(f"GRANT UPDATE (start_ms, text, updated_at) ON {p} TO {WORKER}")

    # The API may announce session changes, never words or gaps.
    op.execute(f"CREATE POLICY live_events_api_types ON live_events AS RESTRICTIVE "
               f"FOR INSERT TO {API} WITH CHECK (type LIKE 'session.%')")

    t = "ws_tickets"  # one use, seconds long; only the hash is kept
    op.create_table(
        t,
        sa.Column("token_hash", sa.Text, nullable=False),
        sa.Column("officer_id", UUID, nullable=False),
        sa.Column("expires_at", TIME, nullable=False),
        sa.PrimaryKeyConstraint("token_hash", name="ws_tickets_pkey"),
        sa.ForeignKeyConstraint(["officer_id"], ["officers.id"],
                                name="ws_tickets_officer_fkey", ondelete="CASCADE"))
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {t} TO {API}")

    # The API's watchdog must know which prisons have calls. Only the IDs leave.
    op.execute(
        "CREATE FUNCTION live_open_prisons() RETURNS SETOF text LANGUAGE sql STABLE "
        "SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS "
        "'SELECT DISTINCT prison_id FROM public.live_sessions WHERE status <> ''ended'''")
    op.execute("REVOKE ALL ON FUNCTION live_open_prisons() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION live_open_prisons() TO {API}")


def downgrade() -> None:
    """Refuses to lose the record of a failure."""
    if op.get_bind().scalar(sa.text(
            "SELECT 1 FROM live_sessions WHERE failure_code IS NOT NULL "
            "OR status = 'ending' LIMIT 1")):
        raise RuntimeError("Cannot downgrade: there are failed or ending live sessions. "
                           "Nothing was changed.")
    s = "live_sessions"
    op.execute("DROP FUNCTION live_open_prisons()")
    op.drop_table("ws_tickets")
    op.execute("DROP POLICY live_events_api_types ON live_events")
    op.drop_table("live_partials")
    op.drop_table("live_workers")
    open_index("status <> 'ended'")
    op.drop_constraint(op.f("live_sessions_failure_check"), s)
    for column in ("failed_at", "failure_code", "missing_audio", "capture_confirmed_at"):
        op.drop_column(s, column)  # the column grants go with it
