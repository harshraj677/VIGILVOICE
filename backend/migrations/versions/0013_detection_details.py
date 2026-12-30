"""Module 3: what a finding is made of, beside its explanation.

`detections.details` holds the interpretation, the indicators with their exact words, the
language and scripts, and the words that support a harmless reading. It is null for
findings made before it. No row is changed.

The worker may now also replace the explanation of a finding awaiting review: when a later
window raises its severity, the old explanation would describe the milder reading. The
row-level policy still stops it at the review.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0008"  # the last one, although its number is lower; 0012 is only proposed

WORKER = "vigilvoice_worker"
COLUMNS = "explanation, innocent_reading, details, model_name, prompt_version"


def upgrade() -> None:
    op.add_column("detections", sa.Column("details", JSONB, nullable=True))
    op.create_check_constraint(op.f("detections_details_check"), "detections",
                               "jsonb_typeof(details) = 'object'")
    op.execute(f"GRANT UPDATE ({COLUMNS}) ON detections TO {WORKER}")


def downgrade() -> None:
    """Refuses to lose what findings are made of."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM detections WHERE details IS NOT NULL LIMIT 1")):
        raise RuntimeError("Cannot downgrade: findings hold details. Nothing was changed.")
    op.execute(f"REVOKE UPDATE ({COLUMNS}) ON detections FROM {WORKER}")
    op.drop_constraint(op.f("detections_details_check"), "detections")
    op.drop_column("detections", "details")
