"""Module 3: how the voice sounded in each line of a transcript, as a model on this machine heard it.

One row for each transcript. `lines` holds, by the ID of the line, the emotion and the numbers
behind it. It is kept apart from the findings: nothing here can change a finding, its severity
or what an officer decided. The API may only read. A private call can have no row.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0016"
down_revision = "0015"

T = "voice_emotions"
TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"


def upgrade() -> None:
    def check(name: str, condition: str) -> sa.CheckConstraint:
        return sa.CheckConstraint(condition, name=op.f(f"{T}_{name}_check"))

    now = sa.text("now()")
    op.create_table(
        T,
        sa.Column("transcript_id", UUID, nullable=False), sa.Column("prison_id", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'queued'")),
        sa.Column("lines", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("model_name", sa.Text), sa.Column("error_code", sa.Text),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", TIME, nullable=False, server_default=now),
        sa.Column("lease_owner", sa.Text), sa.Column("lease_until", TIME),
        sa.Column("created_at", TIME, nullable=False, server_default=now),
        sa.Column("finished_at", TIME),
        sa.PrimaryKeyConstraint("transcript_id", name=f"{T}_pkey"),
        sa.ForeignKeyConstraint(["transcript_id", "prison_id"], ["transcripts.id", "transcripts.prison_id"],
                                name=f"{T}_transcript_fkey", ondelete="CASCADE"),
        check("status", "status IN ('queued','running','done','failed')"),
        check("lines", "jsonb_typeof(lines) = 'object'"),
        check("attempts", "attempts >= 0"),
        check("lease", "(status = 'running') = (lease_owner IS NOT NULL) AND "
                       "(lease_owner IS NULL) = (lease_until IS NULL)"),
        check("finished", "(status IN ('done','failed')) = (finished_at IS NOT NULL)"),
        check("model", "status <> 'done' OR model_name IS NOT NULL"),
        check("error", "status <> 'failed' OR error_code IS NOT NULL"))
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_api_read ON {T} FOR SELECT TO {API} USING ({OWN})")
    op.execute(f"GRANT SELECT ON {T} TO {API}")
    monitored = (f"EXISTS (SELECT 1 FROM transcripts t JOIN calls c ON c.id = t.call_id "
                 f"WHERE t.id = {T}.transcript_id AND c.monitored)")
    op.execute(f"CREATE POLICY {T}_worker_read ON {T} FOR SELECT TO {WORKER} USING (true)")
    op.execute(f"CREATE POLICY {T}_worker_add ON {T} FOR INSERT TO {WORKER} WITH CHECK ({monitored})")
    # What was heard is written once: a finished row stays as it is.
    op.execute(f"CREATE POLICY {T}_worker_update ON {T} FOR UPDATE TO {WORKER} "
               "USING (status IN ('queued','running')) WITH CHECK (true)")
    op.execute(f"GRANT SELECT, INSERT (transcript_id, prison_id), UPDATE (status, lines, model_name, "
               f"error_code, attempts, next_attempt_at, lease_owner, lease_until, finished_at) ON {T} TO {WORKER}")


def downgrade() -> None:
    """Loses what the model heard. It can be made again from the recordings, which stay."""
    op.drop_table(T)
