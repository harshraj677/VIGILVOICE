"""The language of an interim line, and the severity `info` for an unsure, mild finding.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None
TABLES = ("detections", "alerts", "incidents")


def severities(allowed: str) -> None:
    for table in TABLES:
        op.drop_constraint(op.f(f"{table}_severity_check"), table)
        op.create_check_constraint(op.f(f"{table}_severity_check"), table,
                                   f"severity IN ({allowed})")


def upgrade() -> None:
    op.add_column("live_partials", sa.Column("language", sa.Text))
    op.execute("GRANT UPDATE (language) ON live_partials TO vigilvoice_worker")
    severities("'info','low','medium','high','critical'")


def downgrade() -> None:
    for table in TABLES:
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} WHERE severity = 'info' LIMIT 1")):
            raise RuntimeError(f"Cannot downgrade: {table} holds findings of severity info. "
                               "Nothing was changed.")
    severities("'low','medium','high','critical'")
    op.drop_column("live_partials", "language")
