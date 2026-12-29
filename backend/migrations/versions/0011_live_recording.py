"""Module 2: the live worker stores the recording of a call, once.

calls.audio_key and audio_sha256 exist since 0001, and only an upload could fill them.
The worker may now set them for a live call. The trigger holds for every role: a stored
key or hash cannot be changed, which is what makes the hash worth checking later.
"""

from alembic import op

revision = "0011"
down_revision = "0010"

WORKER = "vigilvoice_worker"


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION calls_audio_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF OLD.audio_key IS NOT NULL OR OLD.audio_sha256 IS NOT NULL THEN
                RAISE EXCEPTION 'a stored recording cannot be changed';
            ELSIF OLD.source <> 'live' OR NOT OLD.monitored THEN
                RAISE EXCEPTION 'only a monitored live call is given a recording';
            ELSIF NEW.audio_key IS DISTINCT FROM 'originals/' || OLD.id
                  OR (NEW.audio_sha256 ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
                RAISE EXCEPTION 'a recording needs its own key and a SHA-256';
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER calls_audio_guard BEFORE UPDATE OF audio_key, audio_sha256 "
               "ON calls FOR EACH ROW EXECUTE FUNCTION calls_audio_guard()")
    op.execute(f"GRANT UPDATE (audio_key, audio_sha256) ON calls TO {WORKER}")


def downgrade() -> None:
    """Loses nothing: the columns and what is in them are older than this."""
    op.execute(f"REVOKE UPDATE (audio_key, audio_sha256) ON calls FROM {WORKER}")
    op.execute("DROP TRIGGER calls_audio_guard ON calls")
    op.execute("DROP FUNCTION calls_audio_guard()")
