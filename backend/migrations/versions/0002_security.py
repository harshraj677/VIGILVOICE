"""Idempotency keys, same-prison references and narrower permissions.

No row is changed or deleted. Each direction runs in one transaction, so a
database that does not fit is left as it was.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0002"
down_revision = "0001"

APP = "vigilvoice_api, vigilvoice_worker"


def upgrade() -> None:
    op.add_column("calls", sa.Column("upload_key", UUID))
    op.add_column("calls", sa.Column("request_hash", sa.Text))
    op.create_check_constraint(op.f("calls_upload_key_check"), "calls",
                               "(upload_key IS NULL) = (request_hash IS NULL)")
    op.drop_index("calls_upload_dedupe_key", "calls")
    op.create_index("calls_upload_key_key", "calls", ["prison_id", "upload_key"], unique=True)
    op.create_index("calls_prison_id_audio_sha256_idx", "calls", ["prison_id", "audio_sha256"])

    op.create_unique_constraint("inmates_id_prison_id_key", "inmates", ["id", "prison_id"])
    op.create_unique_constraint("approved_contacts_id_inmate_id_key", "approved_contacts",
                                ["id", "inmate_id"])
    op.drop_constraint("calls_inmate_id_fkey", "calls")
    op.drop_constraint("calls_contact_id_fkey", "calls")
    op.create_foreign_key("calls_inmate_prison_fkey", "calls", "inmates",
                          ["inmate_id", "prison_id"], ["id", "prison_id"])
    op.create_foreign_key("calls_contact_inmate_fkey", "calls", "approved_contacts",
                          ["contact_id", "inmate_id"], ["id", "inmate_id"])
    # A composite foreign key is skipped when any of its columns is null.
    op.create_check_constraint(op.f("calls_contact_needs_inmate_check"), "calls",
                               "contact_id IS NULL OR inmate_id IS NOT NULL")

    op.create_index("audit_log_prev_hash_key", "audit_log", ["prev_hash"], unique=True)
    op.execute(f"REVOKE INSERT, SELECT ON audit_log FROM {APP}")
    op.execute("GRANT INSERT (at, actor, action, object, detail, prev_hash, hash) "
               f"ON audit_log TO {APP}")
    op.execute(f"GRANT SELECT (seq, hash) ON audit_log TO {APP}")
    op.execute(f"REVOKE UPDATE ON calls FROM {APP}")
    op.execute(f"GRANT UPDATE (status, failure_reason, failed_at) ON calls TO {APP}")


def downgrade() -> None:
    """Restores the weaker 0001 rules. Idempotency keys are lost."""
    if op.get_bind().scalar(sa.text(
            "SELECT 1 FROM calls WHERE source = 'upload' "
            "GROUP BY prison_id, audio_sha256, authority_ref "
            "HAVING count(*) > 1 AND audio_sha256 IS NOT NULL "
            "AND authority_ref IS NOT NULL LIMIT 1")):
        raise RuntimeError("Cannot downgrade: there are calls confirmed as separate that "
                           "share audio and authority reference. Nothing was changed.")
    op.execute(f"REVOKE UPDATE ON calls FROM {APP}")
    op.execute(f"GRANT UPDATE ON calls TO {APP}")
    op.execute(f"REVOKE INSERT, SELECT ON audit_log FROM {APP}")
    op.execute(f"GRANT SELECT, INSERT ON audit_log TO {APP}")
    op.drop_index("audit_log_prev_hash_key", "audit_log")

    op.drop_constraint(op.f("calls_contact_needs_inmate_check"), "calls")
    op.drop_constraint("calls_contact_inmate_fkey", "calls")
    op.drop_constraint("calls_inmate_prison_fkey", "calls")
    op.create_foreign_key("calls_inmate_id_fkey", "calls", "inmates", ["inmate_id"], ["id"])
    op.create_foreign_key("calls_contact_id_fkey", "calls", "approved_contacts",
                          ["contact_id"], ["id"])
    op.drop_constraint("approved_contacts_id_inmate_id_key", "approved_contacts")
    op.drop_constraint("inmates_id_prison_id_key", "inmates")

    op.drop_index("calls_prison_id_audio_sha256_idx", "calls")
    op.drop_index("calls_upload_key_key", "calls")
    op.create_index("calls_upload_dedupe_key", "calls",
                    ["prison_id", "audio_sha256", "authority_ref"], unique=True,
                    postgresql_where=sa.text("source = 'upload'"))
    op.drop_constraint(op.f("calls_upload_key_check"), "calls")
    op.drop_column("calls", "request_hash")
    op.drop_column("calls", "upload_key")
