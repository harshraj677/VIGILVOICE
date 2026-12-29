"""PROPOSED, NOT APPLIED. Monitoring orders that can be checked and revoked.

This file is not in migrations/versions, so Alembic never runs it. It needs the approval of
the shared backend's owner and of Module 02. To adopt it, move it to migrations/versions after
0012. It changes no row.

1. monitoring_authorities: the orders that permit monitoring in a prison, each with a period and
   a date of revocation. Once this table exists, authorization.py refuses a call whose order is
   not in it, and ends an open call when its order is revoked. So ENTER THE ORDERS BEFORE USE:
   with an empty table no call is monitored. The API may only read it. An operator writes it.
2. calls_private_contact: the database itself refuses a monitored call to a privileged or
   unverified contact, whatever the code asks for.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID

revision = "0013"
down_revision = "0012"  # set this to the newest migration when it is adopted

API = "vigilvoice_api"
TIME = TIMESTAMP(timezone=True)


def upgrade() -> None:
    t = "monitoring_authorities"
    op.create_table(
        t,
        sa.Column("id", UUID, nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("prison_id", sa.Text, nullable=False),
        sa.Column("reference", sa.Text, nullable=False),
        sa.Column("valid_from", TIME, nullable=False),
        sa.Column("valid_until", TIME),
        sa.Column("revoked_at", TIME),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_at", TIME, nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id", name=f"{t}_pkey"),
        sa.CheckConstraint("length(btrim(reference)) BETWEEN 1 AND 200",
                           name=op.f(f"{t}_reference_check")),
        sa.CheckConstraint("valid_until > valid_from", name=op.f(f"{t}_period_check")))
    op.execute(f"CREATE UNIQUE INDEX {t}_reference_key ON {t} (prison_id, lower(reference))")
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {t}_api_read ON {t} FOR SELECT TO {API} "
               "USING (prison_id = NULLIF(current_setting('app.prison_id', true), ''))")
    op.execute(f"GRANT SELECT ON {t} TO {API}")

    op.execute("""
        CREATE FUNCTION calls_private_contact() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
          IF NEW.monitored AND NEW.contact_id IS NOT NULL AND NOT EXISTS (
              SELECT 1 FROM public.approved_contacts c WHERE c.id = NEW.contact_id
                AND c.privileged IS FALSE AND c.verified_at IS NOT NULL) THEN
            RAISE EXCEPTION 'a call to this contact may not be monitored'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER calls_private_contact BEFORE INSERT OR UPDATE OF monitored, "
               "contact_id ON calls FOR EACH ROW EXECUTE FUNCTION calls_private_contact()")


def downgrade() -> None:
    """Refuses once an order is recorded: it is the reason for calls that were monitored."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM monitoring_authorities LIMIT 1")):
        raise RuntimeError("Monitoring orders are recorded. Nothing was changed.")
    op.execute("DROP TRIGGER calls_private_contact ON calls")
    op.execute("DROP FUNCTION calls_private_contact()")
    op.drop_table("monitoring_authorities")
