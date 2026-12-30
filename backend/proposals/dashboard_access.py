"""PROPOSED, NOT APPLIED. Reading the audit log and closing accounts from the dashboard.

This file is not in migrations/versions, so Alembic never runs it. It needs the approval
of the shared backend's owner. To adopt it, move it to migrations/versions, and set
`revision` and `down_revision` to follow the newest migration there. It changes no row.
Until then the two dashboard screens say that they need a database change.

1. dashboard_audit(...): the API role may read audit entries, but only through this
   function, which returns the entries of the prison set for the transaction. The table
   itself stays closed to it, and stays append-only. The role check (auditors only) is in
   dashboard_api.py.
2. The API role may change officers.active, and no other column. A trigger refuses it
   outside the officer's own prison. The role check (administrators only) is in
   dashboard_api.py.
"""

from alembic import op

revision = "0012"
down_revision = "0019"  # the last one, although its number is higher

API = "vigilvoice_api"
SIGNATURE = "dashboard_audit(bigint, integer, timestamptz, timestamptz, text, text, text)"


def upgrade() -> None:
    # An entry belongs to a prison if an officer of the prison made it, or if it is about
    # something the prison owns. Entries that fit neither are left to the operator.
    op.execute("""
        CREATE FUNCTION dashboard_audit(before_seq bigint, how_many integer, from_at timestamptz,
                                        to_at timestamptz, what text, who text, about text)
        RETURNS TABLE (seq bigint, at timestamptz, actor text, action text, object text,
                       detail jsonb)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          WITH here AS (SELECT NULLIF(current_setting('app.prison_id', true), '') AS prison)
          SELECT l.seq, l.at, l.actor, l.action, l.object, l.detail FROM public.audit_log l
          WHERE (before_seq IS NULL OR l.seq < before_seq)
            AND (from_at IS NULL OR l.at >= from_at) AND (to_at IS NULL OR l.at < to_at)
            AND (what IS NULL OR l.action = what) AND (who IS NULL OR l.actor = who)
            AND (about IS NULL OR l.object = about)
            AND (l.actor IN (SELECT o.id::text FROM public.officers o, here
                             WHERE o.prison_id = here.prison)
              OR ((l.actor LIKE 'system:%' OR l.actor IN ('anonymous', 'operator'))
                  AND l.object IN (
                SELECT 'officer:' || o.id FROM public.officers o, here
                  WHERE o.prison_id = here.prison
                UNION ALL SELECT 'call:' || c.id FROM public.calls c, here
                  WHERE c.prison_id = here.prison
                UNION ALL SELECT 'alert:' || a.id FROM public.alerts a, here
                  WHERE a.prison_id = here.prison
                UNION ALL SELECT 'detection:' || d.id FROM public.detections d, here
                  WHERE d.prison_id = here.prison)))
          ORDER BY l.seq DESC LIMIT least(how_many, 201)
        $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO {API}")

    op.execute(f"""
        CREATE FUNCTION officers_own_prison() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF current_user = '{API}' AND OLD.prison_id IS DISTINCT FROM
              NULLIF(current_setting('app.prison_id', true), '') THEN
            RAISE EXCEPTION 'an account of another prison cannot be changed';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER officers_own_prison BEFORE UPDATE ON officers "
               "FOR EACH ROW EXECUTE FUNCTION officers_own_prison()")
    op.execute(f"GRANT UPDATE (active) ON officers TO {API}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE (active) ON officers FROM {API}")
    op.execute("DROP TRIGGER officers_own_prison ON officers")
    op.execute("DROP FUNCTION officers_own_prison()")
    op.execute(f"DROP FUNCTION {SIGNATURE}")
