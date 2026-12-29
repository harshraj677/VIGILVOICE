"""Module 3: what an officer needs to judge a finding, and a second analysis on request.

A finding keeps how plainly it was said, who or what was named, the time that was named,
what is unclear and what to check. A quote keeps its English translation. The analysis of a
finished transcript keeps a summary. An officer may ask for a call to be analysed again:
the API may only note the request, and the worker then adds a new `run` of jobs, so the
earlier ones and what they cost stay on record. No existing row changes its meaning: what
was found before has no such details, and says so.

0012 and 0013 are proposals (backend/proposals) that are not approved. This one does not
need them. When they are adopted, set their `down_revision` to follow it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP

revision = "0014"
down_revision = "0008"  # the last one, although its number is lower

API, WORKER = "vigilvoice_api", "vigilvoice_worker"
FOUND = ("explicitness", "target", "time_reference", "uncertainty", "review_steps")
RETOLD = "explanation, innocent_reading, provider, model_name, prompt_version"
WINDOW = "detection_jobs_window_key"


def check(table: str, name: str, condition: str) -> None:
    op.create_check_constraint(op.f(f"{table}_{name}_check"), table, condition)


def upgrade() -> None:
    j, d, e = "detection_jobs", "detections", "detection_evidence"
    op.add_column(j, sa.Column("run", sa.Integer, nullable=False, server_default="1"))
    op.add_column(j, sa.Column("summary", sa.Text))
    op.add_column(j, sa.Column("limits", sa.Text))
    check(j, "run", "run >= 1")
    check(j, "summary", "length(summary) BETWEEN 1 AND 2000 AND length(limits) BETWEEN 1 AND 1000")
    op.drop_constraint(WINDOW, j)
    op.create_unique_constraint(WINDOW, j, ["transcript_id", "kind", "last_index", "run"])
    op.execute(f"GRANT UPDATE (summary, limits) ON {j} TO {WORKER}")

    for name in FOUND[:4]:
        op.add_column(d, sa.Column(name, sa.Text))
    op.add_column(d, sa.Column("review_steps", ARRAY(sa.Text), nullable=False,
                               server_default=sa.text("'{}'::text[]")))
    check(d, "explicitness", "explicitness IN ('explicit','implied','unclear')")
    check(d, "details", "length(target) BETWEEN 1 AND 200 AND length(time_reference) BETWEEN 1 "
                        "AND 200 AND length(uncertainty) BETWEEN 1 AND 1000 "
                        "AND cardinality(review_steps) <= 4")
    # Row-level security (0007) still limits the worker to findings that await review.
    op.execute(f"GRANT UPDATE ({', '.join(FOUND)}, {RETOLD}) ON {d} TO {WORKER}")

    op.add_column(e, sa.Column("translation", sa.Text))
    op.add_column(e, sa.Column("translation_unsure", sa.Boolean, nullable=False,
                               server_default=sa.false()))
    check(e, "translation", "length(translation) BETWEEN 1 AND 1000")
    # A translation may be added to a quote. The quote itself can never be changed.
    pending = (f"EXISTS (SELECT 1 FROM {d} WHERE {d}.id = detection_id "
               f"AND {d}.status = 'pending_review')")
    op.execute(f"CREATE POLICY {e}_worker_translate ON {e} FOR UPDATE TO {WORKER} "
               f"USING ({pending}) WITH CHECK ({pending})")
    op.execute(f"GRANT UPDATE (translation, translation_unsure) ON {e} TO {WORKER}")

    op.add_column("calls", sa.Column("analysis_requested_at", TIMESTAMP(timezone=True)))
    op.execute(f"GRANT UPDATE (analysis_requested_at) ON calls TO {API}")


def downgrade() -> None:
    """Refuses to lose what an analysis wrote."""
    if op.get_bind().scalar(sa.text(
            "SELECT 1 WHERE EXISTS (SELECT 1 FROM detection_jobs WHERE run > 1 OR summary IS NOT NULL"
            " OR limits IS NOT NULL) OR EXISTS (SELECT 1 FROM detections WHERE explicitness IS NOT"
            " NULL) OR EXISTS (SELECT 1 FROM detection_evidence WHERE translation IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: there are summaries, translations or details of "
                           "findings. Nothing was changed.")
    j, d, e = "detection_jobs", "detections", "detection_evidence"
    # Revoke first: a dropped column keeps its grant in the catalog (see 0004).
    op.execute(f"REVOKE UPDATE (analysis_requested_at) ON calls FROM {API}")
    op.drop_column("calls", "analysis_requested_at")
    op.execute(f"REVOKE UPDATE (translation, translation_unsure) ON {e} FROM {WORKER}")
    op.execute(f"DROP POLICY {e}_worker_translate ON {e}")
    op.drop_column(e, "translation_unsure")
    op.drop_column(e, "translation")
    op.execute(f"REVOKE UPDATE ({', '.join(FOUND)}, {RETOLD}) ON {d} FROM {WORKER}")
    for name in FOUND:
        op.drop_column(d, name)
    op.execute(f"REVOKE UPDATE (summary, limits) ON {j} FROM {WORKER}")
    op.drop_constraint(WINDOW, j)
    op.create_unique_constraint(WINDOW, j, ["transcript_id", "kind", "last_index"])
    for name in ("run", "summary", "limits"):
        op.drop_column(j, name)
