"""Code words that officers manage, and what the live worker hears right now.

`code_words` is a prison's own dictionary, and `code_word_history` who changed it, when and
how. An exact match makes a finding of the new category `code_word`: these words were said,
nothing more. `live_side_status` holds counters and times of each side of a call for the
officer's screen: no sound and no words.

Existing rows are not changed. The two category rules only become wider.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID

revision = "0015"
down_revision = "0014"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"
OLD = ("'threat','abuse','coercion','planned_violence','escape',"
       "'prohibited_activity','distress'")
NEW = f"{OLD},'code_word'"


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def col(name: str, kind: Any = sa.Text, null: bool = False,
        default: str | None = None) -> sa.Column[Any]:
    return sa.Column(name, kind, nullable=null,
                     server_default=None if default is None else sa.text(default))


def categories(allowed: str) -> None:
    rules = {
        "detections": ("category", f"category IN ({allowed})"),
        "incidents": ("category", f"category IN ({allowed},'help_request','other')"),
        "alerts": ("source", f"(source = 'ai' AND category IN ({allowed}) "
                             "AND detection_id IS NOT NULL AND source_event_id IS NULL "
                             "AND start_ms IS NOT NULL AND end_ms IS NOT NULL) OR "
                             "(source = 'help_button' AND category = 'help_request' "
                             "AND severity = 'critical' AND detection_id IS NULL "
                             "AND source_event_id IS NOT NULL)")}
    for table, (name, condition) in rules.items():
        op.drop_constraint(op.f(f"{table}_{name}_check"), table)
        op.create_check_constraint(op.f(f"{table}_{name}_check"), table, condition)


def upgrade() -> None:
    categories(NEW)

    w = "code_words"
    op.create_table(
        w,
        sa.Column("id", UUID, nullable=False, server_default=sa.text("gen_random_uuid()")),
        col("prison_id"), col("phrase"), col("phrase_key"),
        col("aliases", ARRAY(sa.Text), default="'{}'"), col("language"), col("meaning"),
        col("severity", default="'medium'"), col("active", sa.Boolean, default="true"),
        col("created_by", UUID), col("created_at", TIME, default="now()"),
        col("updated_by", UUID), col("updated_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="code_words_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="code_words_id_prison_key"),
        sa.UniqueConstraint("prison_id", "phrase_key", name="code_words_phrase_key"),
        *(sa.ForeignKeyConstraint([c, "prison_id"], ["officers.id", "officers.prison_id"],
                                  name=f"{w}_{c}_fkey") for c in ("created_by", "updated_by")),
        check(w, "text", "length(phrase) BETWEEN 2 AND 100 AND length(phrase_key) >= 2 "
                         "AND length(meaning) BETWEEN 3 AND 200"),
        check(w, "aliases", "cardinality(aliases) <= 20"),
        check(w, "language", "language IN ('hi-IN','kn-IN','en-IN','mixed')"),
        check(w, "severity", "severity IN ('low','medium','high')"))

    h = "code_word_history"
    op.create_table(
        h,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("code_word_id", UUID), col("prison_id"), col("officer_id", UUID), col("action"),
        col("detail", JSONB, default="'{}'::jsonb"), col("created_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="code_word_history_pkey"),
        sa.ForeignKeyConstraint(["code_word_id", "prison_id"],
                                ["code_words.id", "code_words.prison_id"],
                                name="code_word_history_word_fkey"),
        sa.ForeignKeyConstraint(["officer_id", "prison_id"],
                                ["officers.id", "officers.prison_id"],
                                name="code_word_history_officer_fkey"),
        check(h, "action", "action IN ('created','updated','deactivated','activated')"))
    op.create_index("code_word_history_word_idx", h, ["code_word_id", "id"])

    t = "live_side_status"
    op.create_table(
        t,
        col("call_id", UUID), col("side"), col("prison_id"),
        col("frames", sa.BigInteger, default="0"), col("audio_ms", sa.BigInteger, default="0"),
        col("discarded_frames", sa.BigInteger, default="0"),
        col("untranscribed_ms", sa.BigInteger, default="0"),
        col("waiting_ms", sa.Integer, default="0"),
        col("last_audio_at", TIME, null=True), col("last_sound_at", TIME, null=True),
        col("provider_state"), col("provider_reason", null=True),
        col("updated_at", TIME, default="clock_timestamp()"),
        sa.PrimaryKeyConstraint("call_id", "side", name="live_side_status_pkey"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"],
                                ["live_sessions.call_id", "live_sessions.prison_id"],
                                name="live_side_status_session_fkey", ondelete="CASCADE"),
        check(t, "side", "side IN ('inmate','outside')"),
        check(t, "state", "provider_state IN ('off','idle','open','retrying','stopped')"))

    for table in (w, h, t):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_api_read ON {table} FOR SELECT TO {API} USING ({OWN})")
        op.execute(f"GRANT SELECT ON {table} TO {API}")
    for table in (w, h):  # nothing here can be deleted, nor its history changed
        op.execute(f"CREATE POLICY {table}_api_write ON {table} FOR INSERT TO {API} "
                   f"WITH CHECK ({OWN})")
        op.execute(f"GRANT INSERT ON {table} TO {API}")
    op.execute(f"CREATE POLICY {w}_api_update ON {w} FOR UPDATE TO {API} "
               f"USING ({OWN}) WITH CHECK ({OWN})")
    op.execute("GRANT UPDATE (phrase, phrase_key, aliases, language, meaning, severity, active, "
               f"updated_by, updated_at) ON {w} TO {API}")
    op.execute(f"CREATE POLICY {w}_worker_read ON {w} FOR SELECT TO {WORKER} USING (true)")
    op.execute(f"GRANT SELECT ON {w} TO {WORKER}")
    op.execute(f"CREATE POLICY {t}_worker_all ON {t} TO {WORKER} USING (true) WITH CHECK (true)")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {WORKER}")


def downgrade() -> None:
    """Refuses to lose the dictionary or findings made from it."""
    for table, where in (("code_words", ""), ("detections", "WHERE category = 'code_word'"),
                         ("incidents", "WHERE category = 'code_word'")):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} {where} LIMIT 1")):
            raise RuntimeError(f"Cannot downgrade: {table} holds code words. "
                               "Nothing was changed.")
    op.drop_table("live_side_status")
    op.drop_table("code_word_history")
    op.drop_table("code_words")
    categories(OLD)
