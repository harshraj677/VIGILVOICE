"""Two AI providers: the workers may correct which one did the work.

A job is queued, and a transcript opened, for the provider chosen at the time. If the other
one then does the work (a fallback, or a changed setting), the record must name that one.
Rights to columns only: no table, column or row changes.
"""

from alembic import op

revision = "0014"
down_revision = "0013"

WORKER = "vigilvoice_worker"
RIGHTS = {"detection_jobs": "provider, model_name, prompt_version",
          "detections": "provider", "transcripts": "provider, model_name"}


def upgrade() -> None:
    for table, columns in RIGHTS.items():
        op.execute(f"GRANT UPDATE ({columns}) ON {table} TO {WORKER}")


def downgrade() -> None:
    for table, columns in RIGHTS.items():
        op.execute(f"REVOKE UPDATE ({columns}) ON {table} FROM {WORKER}")
