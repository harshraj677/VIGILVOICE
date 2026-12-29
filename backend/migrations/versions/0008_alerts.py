"""Module 4: alerts, incidents and their histories.

An alert asks a person to look at one finding, or at one help request. It is never
proof and starts nothing by itself. A trigger refuses an `ai` alert that does not
copy a real finding exactly, and any change of state that is not in the lifecycle.
No app role can delete anything here, or change a history row.

Alert and incident events join `live_events`, so dashboards keep one ordered feed.
They have no live session (an uploaded recording has none), so their `call_id`
column is null and the call, if any, is in the payload.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0008"
down_revision = "0011"  # it joined after 0009 to 0011: see CONTRIBUTING.md

TIME = TIMESTAMP(timezone=True)
OWN = "prison_id = NULLIF(current_setting('app.prison_id', true), '')"
API, WORKER = "vigilvoice_api", "vigilvoice_worker"
FOUND = ("'threat','abuse','coercion','planned_violence','escape',"
         "'prohibited_activity','distress'")
SEVERITY = "severity IN ('low','medium','high','critical')"
SESSION_TYPES = ("'session.started','session.participant_joined','session.participant_left',"
                 "'session.status_changed','session.ended','session.error','transcript.final',"
                 "'transcript.gap'")
NEW_TYPES = ("'alert.created','alert.assigned','alert.acknowledged','alert.escalated',"
             "'alert.updated','incident.created','incident.status_changed','incident.updated'")


def check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"{table}_{name}_check"))


def col(name: str, kind: Any = sa.Text, null: bool = False,
        default: str | None = None) -> sa.Column[Any]:
    return sa.Column(name, kind, nullable=null,
                     server_default=None if default is None else sa.text(default))


def officer_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    """An officer of the same prison."""
    return sa.ForeignKeyConstraint([column, "prison_id"], ["officers.id", "officers.prison_id"],
                                   name=f"{table}_{column}_fkey")


def history(table: str, parent: str, key: str, actions: str) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        col(key, UUID), col("prison_id"), col("actor"), col("officer_id", UUID, null=True),
        col("action"), col("from_status", null=True), col("to_status", null=True),
        col("note", null=True), col("detail", JSONB, default="'{}'::jsonb"),
        col("created_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name=f"{table}_pkey"),
        sa.ForeignKeyConstraint([key, "prison_id"], [f"{parent}.id", f"{parent}.prison_id"],
                                name=f"{table}_{key}_fkey"),
        officer_fk(table, "officer_id"),
        check(table, "action", f"action IN ({actions})"),
        check(table, "note", "length(note) BETWEEN 3 AND 2000"))
    op.create_index(f"{table}_{key}_idx", table, [key, "id"])


def upgrade() -> None:
    a = "alerts"
    op.create_table(
        a,
        sa.Column("id", UUID, nullable=False, server_default=sa.text("gen_random_uuid()")),
        col("prison_id"), col("source"), col("detection_id", UUID, null=True),
        col("source_event_id", UUID, null=True), col("call_id", UUID),
        col("category"), col("severity"),
        col("start_ms", sa.Integer, null=True), col("end_ms", sa.Integer, null=True),
        col("source_at", TIME), col("status", default="'open'"),
        col("assigned_to", UUID, null=True), col("assigned_at", TIME, null=True),
        col("acknowledged_at", TIME, null=True), col("review_started_at", TIME, null=True),
        col("escalated_at", TIME, null=True), col("closed_at", TIME, null=True),
        col("closed_by", UUID, null=True), col("assessment", null=True),
        col("closure_reason", null=True),
        col("created_at", TIME, default="now()"), col("updated_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="alerts_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="alerts_id_prison_key"),
        # One alert per finding, and per press of a help button, however often it arrives.
        sa.UniqueConstraint("detection_id", name="alerts_detection_key"),
        sa.UniqueConstraint("prison_id", "source_event_id", name="alerts_source_event_key"),
        sa.ForeignKeyConstraint(["detection_id", "prison_id"],
                                ["detections.id", "detections.prison_id"],
                                name="alerts_detection_fkey"),
        sa.ForeignKeyConstraint(["call_id", "prison_id"], ["calls.id", "calls.prison_id"],
                                name="alerts_call_fkey"),
        officer_fk(a, "assigned_to"), officer_fk(a, "closed_by"),
        check(a, "severity", SEVERITY),
        check(a, "status", "status IN ('open','acknowledged','under_review','escalated',"
                           "'resolved','dismissed')"),
        # A help request carries no AI fields, and no AI finding can pose as one.
        check(a, "source", f"(source = 'ai' AND category IN ({FOUND}) "
                           "AND detection_id IS NOT NULL AND source_event_id IS NULL "
                           "AND start_ms IS NOT NULL AND end_ms IS NOT NULL) OR "
                           "(source = 'help_button' AND category = 'help_request' "
                           "AND severity = 'critical' AND detection_id IS NULL "
                           "AND source_event_id IS NOT NULL)"),
        check(a, "span", "0 <= start_ms AND start_ms <= end_ms"),
        check(a, "assigned", "(assigned_to IS NULL) = (assigned_at IS NULL) AND "
                             "(status NOT IN ('acknowledged','under_review') "
                             "OR assigned_to IS NOT NULL)"),
        check(a, "closed", "(status IN ('resolved','dismissed')) = (closed_at IS NOT NULL) AND "
                           "(closed_at IS NULL) = (closed_by IS NULL) AND "
                           "(closed_at IS NULL) = (assessment IS NULL) AND "
                           "(closed_at IS NULL) = (closure_reason IS NULL)"),
        check(a, "assessment", "assessment IS NULL OR "
                               "(status = 'resolved' AND assessment IN ('confirmed','unclear')) "
                               "OR (status = 'dismissed' AND assessment = 'false_alarm')"),
        check(a, "reason", "length(closure_reason) BETWEEN 3 AND 2000"))
    op.create_index("alerts_prison_created_idx", a, ["prison_id", "created_at"])
    op.create_index("alerts_prison_status_idx", a, ["prison_id", "status"])
    op.create_index("alerts_assigned_to_idx", a, ["assigned_to"])
    op.create_index("alerts_call_id_idx", a, ["call_id"])

    op.execute("""
        CREATE FUNCTION alerts_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NEW.status <> 'open' THEN
              RAISE EXCEPTION 'an alert starts open' USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.source = 'ai' AND NOT EXISTS (
                SELECT 1 FROM detections d WHERE d.id = NEW.detection_id
                  AND d.prison_id = NEW.prison_id AND d.call_id = NEW.call_id
                  AND d.category = NEW.category AND d.severity = NEW.severity
                  AND d.start_ms = NEW.start_ms AND d.end_ms = NEW.end_ms
                  AND d.status = 'pending_review') THEN
              RAISE EXCEPTION 'an alert must match a finding awaiting review'
                USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
          END IF;
          IF OLD.status IN ('resolved','dismissed') THEN
            RAISE EXCEPTION 'a closed alert cannot change' USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
              ('open','acknowledged'), ('open','escalated'),
              ('acknowledged','under_review'), ('acknowledged','escalated'),
              ('under_review','escalated'), ('under_review','resolved'),
              ('under_review','dismissed'), ('escalated','under_review'),
              ('escalated','resolved'), ('escalated','dismissed')) THEN
            RAISE EXCEPTION 'an alert cannot go from % to %', OLD.status, NEW.status
              USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.severity <> OLD.severity AND NOT EXISTS (
              SELECT 1 FROM detections d WHERE d.id = NEW.detection_id
                AND d.severity = NEW.severity) THEN
            RAISE EXCEPTION 'severity follows the finding' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute(f"CREATE TRIGGER alerts_guard BEFORE INSERT OR UPDATE ON {a} "
               "FOR EACH ROW EXECUTE FUNCTION alerts_guard()")

    i = "incidents"
    op.create_table(
        i,
        sa.Column("id", UUID, nullable=False, server_default=sa.text("gen_random_uuid()")),
        col("prison_id"), col("title"), col("description"), col("category"), col("severity"),
        col("status", default="'open'"), col("assigned_to", UUID), col("created_by", UUID),
        col("closure_reason", null=True), col("resolved_at", TIME, null=True),
        col("closed_at", TIME, null=True),
        col("created_at", TIME, default="now()"), col("updated_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("id", name="incidents_pkey"),
        sa.UniqueConstraint("id", "prison_id", name="incidents_id_prison_key"),
        officer_fk(i, "assigned_to"), officer_fk(i, "created_by"),
        check(i, "category", f"category IN ({FOUND},'help_request','other')"),
        check(i, "severity", SEVERITY),
        check(i, "status", "status IN ('open','in_progress','resolved','closed')"),
        check(i, "text", "length(title) BETWEEN 3 AND 200 "
                         "AND length(description) BETWEEN 3 AND 5000"),
        check(i, "ended", "(status IN ('resolved','closed')) = (closure_reason IS NOT NULL) AND "
                          "(status = 'closed') = (closed_at IS NOT NULL) AND "
                          "(status <> 'resolved' OR resolved_at IS NOT NULL)"),
        check(i, "reason", "length(closure_reason) BETWEEN 3 AND 2000"))
    op.create_index("incidents_prison_created_idx", i, ["prison_id", "created_at"])
    op.create_index("incidents_prison_status_idx", i, ["prison_id", "status"])
    op.create_index("incidents_assigned_to_idx", i, ["assigned_to"])
    op.execute("""
        CREATE FUNCTION incidents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NEW.status <> 'open' THEN
              RAISE EXCEPTION 'an incident starts open' USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
          END IF;
          IF OLD.status = 'closed' THEN
            RAISE EXCEPTION 'a closed incident cannot change' USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
              ('open','in_progress'), ('open','resolved'), ('open','closed'),
              ('in_progress','resolved'), ('in_progress','closed'),
              ('resolved','in_progress'), ('resolved','closed')) THEN
            RAISE EXCEPTION 'an incident cannot go from % to %', OLD.status, NEW.status
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute(f"CREATE TRIGGER incidents_guard BEFORE INSERT OR UPDATE ON {i} "
               "FOR EACH ROW EXECUTE FUNCTION incidents_guard()")

    m = "incident_alerts"
    op.create_table(
        m,
        col("incident_id", UUID), col("alert_id", UUID), col("prison_id"),
        col("linked_by", UUID), col("linked_at", TIME, default="now()"),
        sa.PrimaryKeyConstraint("incident_id", "alert_id", name="incident_alerts_pkey"),
        sa.ForeignKeyConstraint(["incident_id", "prison_id"],
                                ["incidents.id", "incidents.prison_id"],
                                name="incident_alerts_incident_fkey"),
        sa.ForeignKeyConstraint(["alert_id", "prison_id"], ["alerts.id", "alerts.prison_id"],
                                name="incident_alerts_alert_fkey"),
        officer_fk(m, "linked_by"))
    op.create_index("incident_alerts_alert_id_idx", m, ["alert_id"])

    history("alert_history", a, "alert_id",
            "'created','severity_raised','acknowledged','assigned','review_started',"
            "'evidence_viewed','note','escalated','resolved','dismissed','incident_linked'")
    history("incident_history", i, "incident_id",
            "'created','updated','alert_linked','assigned','note','status_changed'")

    for t in (a, i, m, "alert_history", "incident_history"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_api_read ON {t} FOR SELECT TO {API} USING ({OWN})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {API}")
    for t in (a, i, m):
        op.execute(f"CREATE POLICY {t}_api_write ON {t} FOR INSERT TO {API} WITH CHECK ({OWN})")
    for t in (a, i):
        op.execute(f"CREATE POLICY {t}_api_update ON {t} FOR UPDATE TO {API} "
                   f"USING ({OWN}) WITH CHECK ({OWN})")
    for t in ("alert_history", "incident_history"):  # through the API, a named officer acts
        op.execute(f"CREATE POLICY {t}_api_write ON {t} FOR INSERT TO {API} "
                   f"WITH CHECK ({OWN} AND officer_id IS NOT NULL)")
    # Never the source, the finding, the call, the category or the severity.
    op.execute("GRANT UPDATE (status, assigned_to, assigned_at, acknowledged_at, "
               "review_started_at, escalated_at, closed_at, closed_by, assessment, "
               f"closure_reason, updated_at) ON {a} TO {API}")
    op.execute("GRANT UPDATE (title, description, category, severity, status, assigned_to, "
               f"closure_reason, resolved_at, closed_at, updated_at) ON {i} TO {API}")

    # The worker raises alerts from findings and can only follow the finding after that.
    op.execute(f"GRANT SELECT, INSERT ON {a}, alert_history TO {WORKER}")
    op.execute(f"GRANT UPDATE (severity, start_ms, end_ms, updated_at) ON {a} TO {WORKER}")
    op.execute(f"CREATE POLICY alerts_worker_read ON {a} FOR SELECT TO {WORKER} USING (true)")
    op.execute(f"CREATE POLICY alerts_worker_write ON {a} FOR INSERT TO {WORKER} "
               "WITH CHECK (source = 'ai')")
    op.execute(f"CREATE POLICY alerts_worker_update ON {a} FOR UPDATE TO {WORKER} "
               "USING (source = 'ai') WITH CHECK (source = 'ai')")
    op.execute(f"CREATE POLICY alert_history_worker_read ON alert_history FOR SELECT "
               f"TO {WORKER} USING (true)")
    op.execute(f"CREATE POLICY alert_history_worker_write ON alert_history FOR INSERT "
               f"TO {WORKER} WITH CHECK (officer_id IS NULL "
               "AND action IN ('created','severity_raised'))")

    e = "live_events"
    op.alter_column(e, "call_id", nullable=True)
    op.drop_constraint(op.f("live_events_type_check"), e)
    op.create_check_constraint(op.f("live_events_type_check"), e,
                               f"type IN ({SESSION_TYPES},{NEW_TYPES})")
    op.create_check_constraint(op.f("live_events_call_check"), e,
                               f"(call_id IS NULL) = (type IN ({NEW_TYPES}))")
    op.execute(f"DROP POLICY live_events_api_types ON {e}")
    op.execute(f"CREATE POLICY live_events_api_types ON {e} AS RESTRICTIVE FOR INSERT TO {API} "
               "WITH CHECK (type LIKE 'session.%' OR type LIKE 'alert.%' "
               "OR type LIKE 'incident.%')")


def downgrade() -> None:
    """Refuses to lose alerts, incidents or what officers decided."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM alerts LIMIT 1")):
        raise RuntimeError("Cannot downgrade: there are alerts. Nothing was changed.")
    e = "live_events"
    op.execute(f"DROP POLICY live_events_api_types ON {e}")
    op.execute(f"CREATE POLICY live_events_api_types ON {e} AS RESTRICTIVE FOR INSERT TO {API} "
               "WITH CHECK (type LIKE 'session.%')")
    op.drop_constraint(op.f("live_events_call_check"), e)
    op.drop_constraint(op.f("live_events_type_check"), e)
    op.create_check_constraint(op.f("live_events_type_check"), e, f"type IN ({SESSION_TYPES})")
    op.alter_column(e, "call_id", nullable=False)
    for t in ("incident_history", "alert_history", "incident_alerts", "incidents", "alerts"):
        op.drop_table(t)
    op.execute("DROP FUNCTION incidents_guard()")
    op.execute("DROP FUNCTION alerts_guard()")
