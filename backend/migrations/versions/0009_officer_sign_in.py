"""Officer sign-in: password hashes and sessions (gap G7, shared backend).

Passwords are set only by an operator with the owner's connection
(python -m vigilvoice.officers set-password). The API can read a hash to check a
password and change only the lockout counters: it can never set a password. A
session is kept as the SHA-256 of its token, so a copy of the table signs no one in.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID

revision = "0009"
down_revision = "0007"  # 0008 is Module 4 (alerts), on its own branch: see CONTRIBUTING.md

TIME = TIMESTAMP(timezone=True)
API = "vigilvoice_api"


def upgrade() -> None:
    t = "officer_credentials"
    op.create_table(
        t,
        sa.Column("officer_id", UUID, nullable=False),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("failed_attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("locked_until", TIME, nullable=True),
        sa.Column("changed_at", TIME, nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("officer_id", name="officer_credentials_pkey"),
        sa.ForeignKeyConstraint(["officer_id"], ["officers.id"],
                                name="officer_credentials_officer_fkey", ondelete="CASCADE"),
        sa.CheckConstraint("password_hash LIKE 'scrypt$%'", name=op.f(f"{t}_hash_check")),
        sa.CheckConstraint("failed_attempts >= 0", name=op.f(f"{t}_attempts_check")))
    op.execute(f"GRANT SELECT ON {t} TO {API}")
    op.execute(f"GRANT UPDATE (failed_attempts, locked_until) ON {t} TO {API}")

    t = "officer_sessions"
    op.create_table(
        t,
        sa.Column("token_hash", sa.Text, nullable=False),
        sa.Column("officer_id", UUID, nullable=False),
        sa.Column("created_at", TIME, nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", TIME, nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("ended_at", TIME, nullable=True),
        sa.PrimaryKeyConstraint("token_hash", name="officer_sessions_pkey"),
        sa.ForeignKeyConstraint(["officer_id"], ["officers.id"],
                                name="officer_sessions_officer_fkey", ondelete="CASCADE"),
        sa.CheckConstraint("expires_at > created_at", name=op.f(f"{t}_expiry_check")),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name=op.f(f"{t}_hash_check")))
    op.create_index("officer_sessions_officer_id_idx", t, ["officer_id"])
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {t} TO {API}")
    op.execute(f"GRANT UPDATE (last_seen_at, ended_at) ON {t} TO {API}")


def downgrade() -> None:
    op.drop_table("officer_sessions")
    op.drop_table("officer_credentials")
