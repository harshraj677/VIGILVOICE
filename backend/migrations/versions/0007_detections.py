"""Module 3: analysis jobs, findings and the transcript lines that support them.

A finding (`detections`) is a preliminary indicator for a person to review, never
proof. The worker writes findings but can never review them; an officer can only
move a finding of their own prison from pending to reviewed, once. Only a
monitored call's transcript can be analysed: a trigger refuses any other job.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP, UUID

revision = "0007"
down_revision = "0006"

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"
CATEGORIES = ("'threat','abuse','coercion','planned_violence','escape',"
              "'prohibited_activity','distress'")


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def col(name: str, kind: Any = sa.Text, null: bool = False,
        default: str | None = None) -> sa.Column[Any]:
    return sa.Column(name, kind, nullable=null,
                     server_default=None if default is None else sa.text(default))


def upgrade() -> None:
    # Keys for same-prison foreign keys.
    op.create_unique_constraint("transcript_segments_id_prison_key", "transcript_segments",
                                ["id", "prison_id"])
    op.create_unique_constraint("officers_id_prison_key", "officers", ["id", "prison_id"])

    j = "detection_jobs"
    op.create_table(
        j,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("call_id", UUID), col("prison_id"), col("transcript_id", UUID),
        col("kind"), col("first_index", sa.Integer), col("last_index", sa.Integer),
        col("status", default="'queued'"),
        col("attempts", sa.Integer, default="0"), col("invalid_outputs", sa.Integer, default="0"),
        col("next_attempt_at", TIME, default="now()"), col("last_attempt_at", TIME, null=True),
        col("lease_owner", null=True), col("lease_until", TIME, null=True),
        col("provider"), col("model_name"), col("prompt_version"),
        col("provider_request_id", null=True),
        col("input_tokens", sa.Integer, null=True), col("output_tokens", sa.Integer, null=True),
        col("findings", sa.Integer, default="0"), col("rejected", sa.Integer, default="0"),
        col("error_code", null=True),
        col("created_at", TIME, default="now()"), col("finished_at", TIME, null=True),
        sa.PrimaryKeyConstraint("id", name="detection_jobs_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="detection_jobs_id_prison_key"),
        # The same stretch of the same transcript is analysed once.
        sa.UniqueConstraint("transcript_id", "kind", "last_index", name="detection_jobs_window_key"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name="detection_jobs_call_fkey"),
        sa.ForeignKeyConstraint(["transcript_id", "prison_id"],
                                ["transcripts.id", "transcripts.prison_id"],
                                name="detection_jobs_transcript_fkey"),
        check(j, "kind", "kind IN ('live_window','full')"),
        check(j, "status", "status IN ('queued','running','done','failed','needs_review')"),
        check(j, "range", "0 <= first_index AND first_index <= last_index"),
        check(j, "counts", "attempts >= 0 AND invalid_outputs >= 0 AND findings >= 0 "
                           "AND rejected >= 0"),
        check(j, "finished", "(status IN ('done','failed','needs_review')) = "
                             "(finished_at IS NOT NULL)"),
        check(j, "lease", "(status = 'running') = (lease_until IS NOT NULL)"),
        check(j, "error", "status <> 'failed' OR error_code IS NOT NULL"))
    op.create_index("detection_jobs_due_idx", j, ["next_attempt_at"],
                    postgresql_where=sa.text("status IN ('queued','running')"))
    op.create_index("detection_jobs_call_id_idx", j, ["call_id"])

    op.execute("""
        CREATE FUNCTION detection_jobs_gate() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NOT EXISTS (
              SELECT 1 FROM calls c JOIN transcripts t ON t.call_id = c.id
              WHERE c.id = NEW.call_id AND t.id = NEW.transcript_id AND c.monitored
                AND t.status IN ('processing','completed','partial')) THEN
            RAISE EXCEPTION 'this transcript may not be analysed'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute(f"CREATE TRIGGER detection_jobs_gate BEFORE INSERT ON {j} "
               "FOR EACH ROW EXECUTE FUNCTION detection_jobs_gate()")

    d = "detections"
    op.create_table(
        d,
        sa.Column("id", UUID, nullable=False, server_default=sa.text("gen_random_uuid()")),
        col("call_id", UUID), col("prison_id"), col("transcript_id", UUID),
        col("job_id", sa.BigInteger), col("last_job_id", sa.BigInteger),
        col("category"), col("severity"), col("specificity"), col("immediacy"),
        col("certainty"), col("explanation"), col("innocent_reading"),
        col("start_ms", sa.Integer), col("end_ms", sa.Integer),
        col("channels", ARRAY(sa.Text)), col("languages", ARRAY(sa.Text)),
        col("incomplete", sa.Boolean), col("times_seen", sa.Integer, default="1"),
        col("provider"), col("model_name"), col("prompt_version"),
        col("status", default="'pending_review'"),
        col("review_outcome", null=True), col("reviewed_by", UUID, null=True),
        col("reviewed_at", TIME, null=True), col("review_note", null=True),
        col("created_at", TIME, default="now()"), col("updated_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="detections_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="detections_id_prison_key"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name="detections_call_fkey"),
        sa.ForeignKeyConstraint(["transcript_id", "prison_id"],
                                ["transcripts.id", "transcripts.prison_id"],
                                name="detections_transcript_fkey"),
        sa.ForeignKeyConstraint(["job_id", "prison_id"],
                                ["detection_jobs.id", "detection_jobs.prison_id"],
                                name="detections_job_fkey"),
        sa.ForeignKeyConstraint(["last_job_id", "prison_id"],
                                ["detection_jobs.id", "detection_jobs.prison_id"],
                                name="detections_last_job_fkey"),
        sa.ForeignKeyConstraint(["reviewed_by", "prison_id"], ["officers.id", "officers.prison_id"],
                                name="detections_reviewer_fkey"),
        check(d, "category", f"category IN ({CATEGORIES})"),
        check(d, "severity", "severity IN ('low','medium','high','critical')"),
        check(d, "specificity", "specificity IN ('none','some','high')"),
        check(d, "immediacy", "immediacy IN ('none','days','now')"),
        check(d, "certainty", "certainty IN ('low','medium','high')"),
        check(d, "span", "0 <= start_ms AND start_ms <= end_ms"),
        check(d, "seen", "times_seen >= 1"),
        check(d, "text", "length(explanation) BETWEEN 1 AND 1000 "
                         "AND length(innocent_reading) BETWEEN 1 AND 1000"),
        check(d, "status", "status IN ('pending_review','reviewed')"),
        check(d, "outcome", "review_outcome IN ('concern','no_concern')"),
        check(d, "reviewed", "(status = 'reviewed') = (review_outcome IS NOT NULL) AND "
                             "(status = 'reviewed') = (reviewed_by IS NOT NULL) AND "
                             "(status = 'reviewed') = (reviewed_at IS NOT NULL) AND "
                             "(status = 'reviewed') = (review_note IS NOT NULL)"),
        check(d, "note", "length(review_note) BETWEEN 3 AND 2000"))
    op.create_index("detections_prison_created_idx", d, ["prison_id", "created_at"])
    op.create_index("detections_call_id_idx", d, ["call_id"])

    e = "detection_evidence"
    op.create_table(
        e,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col("detection_id", UUID), col("prison_id"), col("segment_id", sa.BigInteger),
        col("job_id", sa.BigInteger), col("quote"), col("channel"),
        col("start_ms", sa.Integer), col("end_ms", sa.Integer), col("lang", null=True),
        col("timing"), col("created_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="detection_evidence_pkey"),
        sa.UniqueConstraint("detection_id", "segment_id", "quote",
                            name="detection_evidence_quote_key"),
        sa.ForeignKeyConstraint(["detection_id", "prison_id"],
                                ["detections.id", "detections.prison_id"],
                                name="detection_evidence_detection_fkey"),
        sa.ForeignKeyConstraint(["segment_id", "prison_id"],
                                ["transcript_segments.id", "transcript_segments.prison_id"],
                                name="detection_evidence_segment_fkey"),
        sa.ForeignKeyConstraint(["job_id", "prison_id"],
                                ["detection_jobs.id", "detection_jobs.prison_id"],
                                name="detection_evidence_job_fkey"),
        check(e, "quote", "length(quote) BETWEEN 2 AND 500"),
        check(e, "span", "0 <= start_ms AND start_ms <= end_ms"))
    op.create_index("detection_evidence_detection_id_idx", e, ["detection_id"])

    for t in (j, d, e):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_api_read ON {t} FOR SELECT TO {API} USING ({OWN})")
        op.execute(f"CREATE POLICY {t}_worker_read ON {t} FOR SELECT TO {WORKER} USING (true)")
        op.execute(f"GRANT SELECT ON {t} TO {API}")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {WORKER}")
    op.execute(f"CREATE POLICY {j}_worker_write ON {j} FOR INSERT TO {WORKER} WITH CHECK (true)")
    op.execute(f"CREATE POLICY {j}_worker_update ON {j} FOR UPDATE TO {WORKER} "
               "USING (true) WITH CHECK (true)")
    op.execute(f"GRANT UPDATE (status, attempts, invalid_outputs, next_attempt_at, "
               "last_attempt_at, lease_owner, lease_until, provider_request_id, input_tokens, "
               f"output_tokens, findings, rejected, error_code, finished_at) ON {j} TO {WORKER}")
    # The worker creates and updates findings only while they await review.
    op.execute(f"CREATE POLICY {d}_worker_write ON {d} FOR INSERT TO {WORKER} "
               "WITH CHECK (status = 'pending_review')")
    op.execute(f"CREATE POLICY {d}_worker_update ON {d} FOR UPDATE TO {WORKER} "
               "USING (status = 'pending_review') WITH CHECK (status = 'pending_review')")
    op.execute(f"GRANT UPDATE (last_job_id, severity, specificity, immediacy, certainty, "
               "start_ms, end_ms, channels, languages, incomplete, times_seen, updated_at) "
               f"ON {d} TO {WORKER}")
    op.execute(f"CREATE POLICY {e}_worker_write ON {e} FOR INSERT TO {WORKER} WITH CHECK "
               f"(EXISTS (SELECT 1 FROM {d} WHERE {d}.id = detection_id "
               f"AND {d}.status = 'pending_review'))")
    # An officer reviews a pending finding of their own prison, once.
    op.execute(f"CREATE POLICY {d}_api_review ON {d} FOR UPDATE TO {API} "
               f"USING ({OWN} AND status = 'pending_review') "
               f"WITH CHECK ({OWN} AND status = 'reviewed')")
    op.execute("GRANT UPDATE (status, review_outcome, reviewed_by, reviewed_at, review_note, "
               f"updated_at) ON {d} TO {API}")


def downgrade() -> None:
    """Refuses to lose findings or the record of what was analysed."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM detection_jobs LIMIT 1")):
        raise RuntimeError("Cannot downgrade: transcripts have been analysed. "
                           "Nothing was changed.")
    op.drop_table("detection_evidence")
    op.drop_table("detections")
    op.drop_table("detection_jobs")
    op.execute("DROP FUNCTION detection_jobs_gate()")
    op.drop_constraint("officers_id_prison_key", "officers")
    op.drop_constraint("transcript_segments_id_prison_key", "transcript_segments")
