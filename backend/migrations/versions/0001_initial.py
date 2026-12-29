"""officers, inmates, approved_contacts, calls and audit_log.

Written by hand: autogenerate does not cover policies, grants or triggers.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0001"
down_revision = None

ROLES = ("vigilvoice_api", "vigilvoice_worker")
TIME = TIMESTAMP(timezone=True)


def uuid_pk() -> sa.Column[str]:
    return sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def required(name: str, kind: Any = sa.Text,
             default: str | None = None) -> sa.Column[object]:
    return sa.Column(name, kind, nullable=False,
                     server_default=sa.text(default) if default else None)


def upgrade() -> None:
    missing = [r for r in ROLES if not op.get_bind().scalar(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": r})]
    if missing:
        raise RuntimeError(f"Missing database roles {missing}. "
                           "Run: python -m vigilvoice.setup_db")

    op.create_table(
        "officers", uuid_pk(),
        required("staff_no"), required("name"), required("role"), required("prison_id"),
        required("active", sa.Boolean, "true"),
        sa.UniqueConstraint("staff_no", name="officers_staff_no_key"),
        sa.CheckConstraint("role IN ('monitor','supervisor','auditor','admin')",
                           name="officers_role_check"))
    op.create_table(
        "inmates", uuid_pk(),
        required("prison_id"), required("prisoner_no"), required("name"),
        required("preferred_lang", default="'kn'"),
        sa.UniqueConstraint("prison_id", "prisoner_no",
                            name="inmates_prison_id_prisoner_no_key"))
    op.create_table(
        "approved_contacts", uuid_pk(),
        sa.Column("inmate_id", UUID, sa.ForeignKey(
            "inmates.id", name="approved_contacts_inmate_id_fkey"), nullable=False),
        required("phone_e164"), required("relation"),
        required("privileged", sa.Boolean, "false"),
        sa.Column("verified_by", UUID, sa.ForeignKey(
            "officers.id", name="approved_contacts_verified_by_fkey")),
        sa.Column("verified_at", TIME),
        sa.UniqueConstraint("inmate_id", "phone_e164",
                            name="approved_contacts_inmate_id_phone_e164_key"))
    op.create_table(
        "calls", uuid_pk(),
        required("source"), required("prison_id"),
        sa.Column("inmate_id", UUID, sa.ForeignKey("inmates.id", name="calls_inmate_id_fkey")),
        sa.Column("contact_id", UUID, sa.ForeignKey(
            "approved_contacts.id", name="calls_contact_id_fkey")),
        sa.Column("authority_ref", sa.Text), sa.Column("notice_played_at", TIME),
        required("monitored", sa.Boolean), required("started_at", TIME),
        sa.Column("ended_at", TIME), sa.Column("audio_key", sa.Text),
        sa.Column("audio_sha256", sa.Text), sa.Column("delete_after", sa.Date),
        required("status"), sa.Column("failure_reason", sa.Text), sa.Column("failed_at", TIME),
        sa.CheckConstraint("source IN ('live','upload')", name="calls_source_check"),
        sa.CheckConstraint("status IN ('queued','live','transcribing','analysing',"
                           "'complete','partial','failed')", name="calls_status_check"),
        sa.CheckConstraint("NOT monitored OR authority_ref IS NOT NULL",
                           name="calls_monitored_authority_check"),
        sa.CheckConstraint("monitored OR audio_key IS NULL",
                           name="calls_private_no_audio_check"),
        sa.CheckConstraint("(status = 'failed') = (failed_at IS NOT NULL) AND "
                           "(status = 'failed') = (failure_reason IS NOT NULL)",
                           name="calls_failure_check"))
    op.create_index("calls_prison_id_started_at_idx", "calls", ["prison_id", "started_at"])
    op.create_index("calls_status_idx", "calls", ["status"])
    op.create_index("calls_upload_dedupe_key", "calls",
                    ["prison_id", "audio_sha256", "authority_ref"], unique=True,
                    postgresql_where=sa.text("source = 'upload'"))
    op.create_table(
        "audit_log",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        required("at", TIME, "now()"), required("actor"), required("action"), required("object"),
        required("detail", JSONB, "'{}'::jsonb"), required("prev_hash"), required("hash"),
        sa.UniqueConstraint("hash", name="audit_log_hash_key"))

    op.execute("ALTER TABLE calls ENABLE ROW LEVEL SECURITY")
    own = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
    op.execute(f"CREATE POLICY calls_api_own_prison ON calls TO vigilvoice_api "
               f"USING ({own}) WITH CHECK ({own})")
    op.execute("CREATE POLICY calls_worker_all ON calls TO vigilvoice_worker "
               "USING (true) WITH CHECK (true)")

    op.execute("GRANT USAGE ON SCHEMA public TO vigilvoice_api, vigilvoice_worker")
    op.execute("GRANT SELECT ON officers TO vigilvoice_api")  # prison and role of the caller
    op.execute("GRANT SELECT, INSERT, UPDATE ON calls TO vigilvoice_api")
    op.execute("GRANT SELECT, UPDATE ON calls TO vigilvoice_worker")
    op.execute("GRANT SELECT, INSERT ON audit_log TO vigilvoice_api, vigilvoice_worker")

    op.execute("CREATE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS "
               "$$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$")
    op.execute("CREATE TRIGGER audit_lock BEFORE UPDATE OR DELETE ON audit_log "
               "FOR EACH ROW EXECUTE FUNCTION audit_is_append_only()")
    op.execute("CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_log "
               "FOR EACH STATEMENT EXECUTE FUNCTION audit_is_append_only()")


def downgrade() -> None:
    """Development only: this destroys the audit log."""
    for table in ("audit_log", "calls", "approved_contacts", "inmates", "officers"):
        op.drop_table(table)
    op.execute("DROP FUNCTION audit_is_append_only()")
