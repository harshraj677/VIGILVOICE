"""Module 3: the Kannada or Hindi wording of a call's report, kept so that it is asked for once.

One row for each call and language. `texts` holds translations by a hash of the exact words
translated, so a translation can never be shown for words that have changed since. The API may
only note that an officer asked; the worker translates. The report, the findings, the quotes and
what officers decided are in other tables, and nothing here can change them. A private call can
have no row.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0015"
down_revision = "0014"

T = "report_translations"
TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"


def upgrade() -> None:
    def check(name: str, condition: str) -> sa.CheckConstraint:
        return sa.CheckConstraint(condition, name=op.f(f"{T}_{name}_check"))

    def number(name: str) -> sa.Column[int]:
        return sa.Column(name, sa.Integer, nullable=False, server_default="0")

    op.create_table(
        T,
        sa.Column("call_id", UUID, nullable=False), sa.Column("language", sa.Text, nullable=False),
        sa.Column("prison_id", sa.Text, nullable=False),
        sa.Column("texts", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("refused", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("requested_at", TIME, nullable=False, server_default=sa.text("now()")),
        sa.Column("finished_at", TIME), sa.Column("error_code", sa.Text),
        number("attempts"), number("requests"),
        sa.Column("next_attempt_at", TIME, nullable=False, server_default=sa.text("now()")),
        sa.Column("last_request_at", TIME),
        sa.Column("lease_owner", sa.Text), sa.Column("lease_until", TIME),
        sa.Column("model_name", sa.Text), sa.Column("prompt_version", sa.Text),
        number("input_tokens"), number("output_tokens"),
        sa.PrimaryKeyConstraint("call_id", "language", name=f"{T}_pkey"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name=f"{T}_call_fkey"),
        check("language", "language IN ('kn','hi')"),
        check("texts", "jsonb_typeof(texts) = 'object' AND jsonb_typeof(refused) = 'object'"),
        check("counts", "attempts >= 0 AND requests >= 0 AND input_tokens >= 0 "
                        "AND output_tokens >= 0"),
        check("lease", "(lease_owner IS NULL) = (lease_until IS NULL)"))
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    monitored = f"EXISTS (SELECT 1 FROM calls c WHERE c.id = {T}.call_id AND c.monitored)"
    op.execute(f"CREATE POLICY {T}_api_read ON {T} FOR SELECT TO {API} USING ({OWN})")
    op.execute(f"CREATE POLICY {T}_api_ask ON {T} FOR INSERT TO {API} "
               f"WITH CHECK ({OWN} AND {monitored})")
    op.execute(f"CREATE POLICY {T}_api_ask_again ON {T} FOR UPDATE TO {API} "
               f"USING ({OWN}) WITH CHECK ({OWN})")
    op.execute(f"GRANT SELECT, INSERT (call_id, language, prison_id), UPDATE (requested_at) "
               f"ON {T} TO {API}")
    op.execute(f"CREATE POLICY {T}_worker_read ON {T} FOR SELECT TO {WORKER} USING (true)")
    op.execute(f"CREATE POLICY {T}_worker_update ON {T} FOR UPDATE TO {WORKER} "
               "USING (true) WITH CHECK (true)")
    op.execute(f"GRANT SELECT, UPDATE (texts, refused, finished_at, error_code, attempts, requests, "
               "next_attempt_at, last_request_at, lease_owner, lease_until, model_name, "
               f"prompt_version, input_tokens, output_tokens) ON {T} TO {WORKER}")


def downgrade() -> None:
    """Loses translations only. They can be made again from the reports, which stay."""
    op.drop_table(T)
