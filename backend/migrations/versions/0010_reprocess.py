"""Module 1: a supervisor can ask for a failed recording to be transcribed again.

The API may only note the request (calls.reprocess_requested_at) and queue the call;
the worker then starts the next transcript version. The API still cannot write
transcripts, and an earlier version is never changed.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP

revision = "0010"
down_revision = "0009"

API = "vigilvoice_api"


def upgrade() -> None:
    op.add_column("calls", sa.Column("reprocess_requested_at", TIMESTAMP(timezone=True),
                                     nullable=True))
    op.execute(f"GRANT UPDATE (reprocess_requested_at) ON calls TO {API}")


def downgrade() -> None:
    # Revoke first: a dropped column keeps its grant in the catalog (see 0004).
    op.execute(f"REVOKE UPDATE (reprocess_requested_at) ON calls FROM {API}")
    op.drop_column("calls", "reprocess_requested_at")
