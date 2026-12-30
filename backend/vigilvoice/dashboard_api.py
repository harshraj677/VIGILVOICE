"""Module 5: what the officer dashboard reads that no other module offers.

/v1/dashboard/...   totals, call history, search, reports, people to choose from,
                    officer accounts, the audit log and the state of the services.

It reads the tables of the other modules and changes none of their rules. Every query
runs inside the officer's own prison, through the database's row security. Roles
follow VIGILVOICE_DOCS/08_SECURITY_PRIVACY/ACCESS_CONTROL.md. Nothing here ranks or
scores a person.
"""

import asyncio
import csv
import io
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Text, cast, exists, func, or_, select, text, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from . import audit, auth, authorization, file_names, posture
from .auth import Officer
from .db import transaction
from .detection import FoundCategory
from .errors import ApiError
from .heartbeat import latest
from .live import ApiLive, monitoring
from .models import (Alert, ApprovedContact, Call, Inmate, LiveSession, Transcript,
                     TranscriptSegment)
from .models import Officer as OfficerRow
from .names import marks, pattern, says
from .provider import explain
from .providers import model_of, switched_on

log = logging.getLogger(__name__)
ZONE = "Asia/Kolkata"
IST = ZoneInfo(ZONE)
NOT_FOUND = "Not found"
UNAVAILABLE = "The service is unavailable. Try again."
EXPORT_LIMIT = 10_000
MAX_DAYS = 366
Source = Literal["live", "upload"]


def never_stored(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/v1/dashboard", dependencies=[Depends(never_stored)])


# Who may ask

async def _development(request: HTTPConnection) -> Officer:
    """Any active officer, by the development header. Only for a backend whose auth.py
    has no `signed_in` yet; delete this once officer sign-in is merged."""
    settings = request.app.state.settings
    if not (settings.dev_auth and settings.app_env == "development"):
        raise ApiError(503, "Sign-in is not built yet.")
    if not auth.is_local(request):
        raise ApiError(403, "Development sign-in works only on this machine.")
    staff_no = request.headers.get("x-dev-officer", "").strip()
    if not staff_no:
        raise ApiError(401, "Sign in again")
    async with database():
        async with transaction(request.app.state.sessions) as s:
            row = await s.scalar(select(OfficerRow).where(
                OfficerRow.staff_no == staff_no, OfficerRow.active))
    if row is None:
        raise ApiError(401, "Sign in again")
    return Officer(id=str(row.id), prison_id=row.prison_id, role=row.role)


SignedIn = Callable[[HTTPConnection], Awaitable[Officer]]
signed_in: SignedIn = getattr(auth, "signed_in", None) or _development


def allow(*roles: str) -> Any:
    """Only these roles. A refusal is audited."""
    async def check(request: Request) -> Officer:
        officer = await signed_in(request)
        if officer.role not in roles:
            async with database(), transaction(request.app.state.sessions) as s:
                await audit.append(s, officer.id, "access_refused",
                                   f"page:{request.url.path[:80]}", {"status": 403})
            raise ApiError(403, "Your role cannot open this.")
        return officer
    return Depends(check)


ANYONE = ("monitor", "supervisor", "auditor", "admin")
REVIEWERS = ("monitor", "supervisor")


@asynccontextmanager
async def database() -> AsyncIterator[None]:
    """Turn a database failure into 503 without saying what failed."""
    try:
        yield
    except ApiError:
        raise
    except Exception:
        log.exception("dashboard request failed")
        raise ApiError(503, UNAVAILABLE) from None


@asynccontextmanager
async def scoped(request: Request, officer: Officer) -> AsyncIterator[AsyncSession]:
    """One transaction that sees the officer's own prison only."""
    async with database(), transaction(request.app.state.sessions, officer.prison_id) as s:
        yield s


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def parse_cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    try:
        at, number = cursor.split("|")
        moment = datetime.fromisoformat(at.replace(" ", "+"))
        if moment.tzinfo is None:
            raise ValueError
        return moment, UUID(number)
    except ValueError:
        raise ApiError(422, "The cursor is not valid.") from None


def day_range(first: date | None, last: date | None) -> tuple[datetime | None, datetime | None]:
    """Whole days in India, as [start, end)."""
    if first and last and first > last:
        raise ApiError(422, "The first day is after the last day.")
    def midnight(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=IST)
    try:
        return (midnight(first) if first else None,
                midnight(last + timedelta(days=1)) if last else None)
    except OverflowError:
        raise ApiError(422, "The date is not valid.") from None


@router.get("/me")
async def me(request: Request, officer: Officer = allow(*ANYONE)) -> dict[str, Any]:
    async with scoped(request, officer) as s:
        row = await s.get(OfficerRow, UUID(officer.id))
    if row is None:
        raise ApiError(401, "Sign in again")
    return {"id": officer.id, "staffNo": row.staff_no, "name": row.name, "role": officer.role,
            "prisonId": officer.prison_id}


# Totals

# Analysed: every whole-call analysis of the call finished. A failed or running one is not.
ANALYSED = """(EXISTS (SELECT 1 FROM detection_jobs j WHERE j.call_id = c.id AND j.kind = 'full')
    AND NOT EXISTS (SELECT 1 FROM detection_jobs j WHERE j.call_id = c.id AND j.kind = 'full'
                    AND j.status <> 'done' AND NOT EXISTS (
                        SELECT 1 FROM detection_jobs n WHERE n.transcript_id = j.transcript_id
                        AND n.kind = 'full' AND n.run > j.run)))"""
RECORDINGS = f"""SELECT count(*) AS received,
    count(*) FILTER (WHERE {ANALYSED}) AS analysed,
    count(*) FILTER (WHERE c.status = 'failed') AS failed,
    count(*) FILTER (WHERE c.status IN ('queued','transcribing','analysing')
                     AND NOT {ANALYSED}) AS waiting
    FROM calls c WHERE c.source = 'upload'"""


async def one(s: AsyncSession, sql: str, **params: Any) -> dict[str, Any]:
    return dict((await s.execute(text(sql), params)).mappings().one())


async def many(s: AsyncSession, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in (await s.execute(text(sql), params)).mappings()]


async def tally(s: AsyncSession, column: str, table: str, where: str = "true",
                **params: Any) -> dict[str, int]:
    """Counts by a column. The names are fixed in this file, never from a request."""
    rows = await many(s, f"SELECT {column} AS k, count(*) AS n FROM {table} WHERE {where} "
                         f"GROUP BY 1", **params)
    return {str(r["k"]): int(r["n"]) for r in rows}


HISTORY = """SELECT 'alert' AS about, h.alert_id AS about_id, h.id, h.officer_id, h.action,
        h.from_status, h.to_status, h.note, h.created_at FROM alert_history h
    WHERE h.officer_id IS NOT NULL AND h.actor <> 'device:help_button'
    UNION ALL SELECT 'incident', i.incident_id, i.id, i.officer_id, i.action,
        i.from_status, i.to_status, i.note, i.created_at FROM incident_history i
    WHERE i.officer_id IS NOT NULL"""


def act(r: dict[str, Any], remarks: bool) -> dict[str, Any]:
    return {"id": f"{r['about']}-{r['id']}", "about": r["about"], "aboutId": str(r["about_id"]),
            "officerId": str(r["officer_id"]), "officerName": r["name"], "action": r["action"],
            "fromStatus": r["from_status"], "toStatus": r["to_status"],
            "note": r["note"] if remarks else None, "hasNote": r["note"] is not None,
            "at": iso(r["created_at"])}


@router.get("/summary")
async def summary(request: Request, officer: Officer = allow(*ANYONE)) -> dict[str, Any]:
    today = datetime.now(IST).date()
    start, _ = day_range(today, today)
    async with database():
        workers, clock, _ = await ApiLive(request.app.state.sessions).health(
            request.app.state.settings.worker_stale_s)
    async with scoped(request, officer) as s:
        recordings = await one(s, RECORDINGS)
        rows = (await s.execute(select(LiveSession, Call.monitored)
                                .join(Call, Call.id == LiveSession.call_id)
                                .where(LiveSession.status.in_(("waiting", "ready", "active"))))
                ).all()
        states = [monitoring(live, monitored, workers, clock) for live, monitored in rows]
        since = {"since": start}
        today_sql = "created_at >= :since"
        status = await tally(s, "status", "alerts")
        severity = await tally(s, "severity", "alerts", today_sql, **since)
        category = await tally(s, "category", "alerts", today_sql, **since)
        incidents = await tally(s, "status", "incidents")
        activity = None
        if officer.role in REVIEWERS:  # they can already open each of these histories
            activity = [act(r, False) for r in await many(
                s, f"SELECT x.*, o.name FROM ({HISTORY}) x JOIN officers o ON o.id = x.officer_id "
                   "ORDER BY x.created_at DESC, x.about, x.id DESC LIMIT 8")]
    return {"day": today.isoformat(), "timeZone": ZONE, "recordings": recordings,
            "live": {"active": len(states), "monitored": states.count("monitored"),
                     "private": states.count("private")},
            "alerts": {"pending": sum(status.get(k, 0) for k in OPEN), "byStatus": status,
                       "today": sum(severity.values()), "todayBySeverity": severity,
                       "todayByCategory": category},
            "incidents": incidents, "activity": activity}


OPEN = ("open", "acknowledged", "under_review", "escalated")


# Calls already stored

MOST_NAMED = 5000  # recordings, newest first, whose file names one search looks through


async def names_of(request: Request, call_ids: list[UUID]) -> dict[UUID, str]:
    """The file names of these recordings. They never change, so each is read once."""
    known: dict[UUID, str] = request.app.state.file_names
    if missing := [i for i in call_ids if i not in known]:
        known.update(await asyncio.to_thread(file_names.read, request.app.state.uploads.store,
                                             missing))
    return {i: known[i] for i in call_ids if i in known}


def call_row(c: Call, run: Transcript | None, alerts: int, pending: int,
             file_name: str | None = None) -> dict[str, Any]:
    ended = (c.ended_at - c.started_at).total_seconds() * 1000 if c.ended_at else None
    return {"callId": str(c.id), "fileName": file_name, "source": c.source, "status": c.status,
            "monitored": c.monitored, "startedAt": iso(c.started_at), "endedAt": iso(c.ended_at),
            "failure": c.failure_reason, "failedAt": iso(c.failed_at),
            "authorityRef": c.authority_ref, "hasAudio": c.audio_key is not None,
            "transcript": None if run is None else {
                "status": run.status, "version": run.version, "languages": run.detected_languages,
                "durationMs": run.audio_duration_ms, "gaps": len(run.gaps),
                "completedAt": iso(run.completed_at)},
            "durationMs": run.audio_duration_ms if run and run.audio_duration_ms
            else round(ended) if ended is not None else None,
            "alerts": alerts, "pendingAlerts": pending}


@router.get("/calls")
async def calls(request: Request, source: Source | None = None,
                status: Literal["queued", "live", "transcribing", "analysing", "complete",
                                "partial", "failed"] | None = None,
                language: str | None = Query(None, max_length=20),
                first: date | None = Query(None, alias="from"),
                last: date | None = Query(None, alias="to"),
                transcribed: bool = False, number: str | None = Query(None, max_length=36),
                q: str | None = Query(None, max_length=100),
                category: FoundCategory | None = None, waiting: bool = False,
                limit: int = Query(50, ge=1, le=100), cursor: str | None = None,
                officer: Officer = allow(*REVIEWERS)) -> dict[str, Any]:
    """Live calls and recordings of this prison, newest first. `q`: the beginning of a call
    number, or part of the file name or the authority. A name in the file name is also found
    by its sound (names.py). `category`: with an alert of it. `waiting`: for an officer."""
    start, end = day_range(first, last)
    after = parse_cursor(cursor)
    n = (select(Alert.call_id, func.count().label("n"),
                func.count().filter(Alert.status.in_(OPEN)).label("pending"))
         .group_by(Alert.call_id).subquery())
    query = (select(Call, Transcript, func.coalesce(n.c.n, 0), func.coalesce(n.c.pending, 0))
             .outerjoin(Transcript, (Transcript.call_id == Call.id) & Transcript.is_current)
             .outerjoin(n, n.c.call_id == Call.id))
    if source:
        query = query.where(Call.source == source)
    if status:
        query = query.where(Call.status == status)
    if language:
        query = query.where(Transcript.detected_languages.contains([language]))
    if start:
        query = query.where(Call.started_at >= start)
    if end:
        query = query.where(Call.started_at < end)
    if transcribed:
        query = query.where(Transcript.id.is_not(None))
    if number:
        query = query.where(cast(Call.id, Text).startswith(number.strip().lower(),
                                                           autoescape=True))
    if category:
        query = query.where(exists().where(Alert.call_id == Call.id, Alert.category == category))
    if waiting:
        query = query.where(func.coalesce(n.c.pending, 0) > 0)
    wanted = " ".join((q or "").split())
    if after:
        query = query.where(tuple_(Call.started_at, Call.id) < tuple_(
            *after, types=[Call.started_at.type, Call.id.type]))
    async with scoped(request, officer) as s:
        if wanted:
            stored = list(await s.scalars(select(Call.id).where(Call.source == "upload").order_by(
                Call.started_at.desc()).limit(MOST_NAMED)))
            named = [i for i, name in (await names_of(request, stored)).items()
                     if says(wanted, name)]
            query = query.where(or_(
                cast(Call.id, Text).startswith(wanted.lower(), autoescape=True),
                Call.authority_ref.icontains(wanted, autoescape=True), Call.id.in_(named)))
        rows = (await s.execute(query.order_by(Call.started_at.desc(), Call.id.desc())
                                .limit(limit + 1))).all()
        languages = [r["l"] for r in await many(
            s, "SELECT DISTINCT unnest(detected_languages) AS l FROM transcripts "
               "WHERE is_current ORDER BY 1")]
        await audit.append(s, officer.id, "calls_list", f"prison:{officer.prison_id}",
                           {"count": min(len(rows), limit)})
    end_row = rows[limit - 1][0] if len(rows) > limit else None
    names = await names_of(request, [r[0].id for r in rows[:limit] if r[0].source == "upload"])
    return {"calls": [call_row(*r, names.get(r[0].id)) for r in rows[:limit]],
            "languages": languages,
            "nextCursor": f"{iso(end_row.started_at)}|{end_row.id}" if end_row else None}


@router.get("/calls/{call_id}")
async def call(call_id: UUID, request: Request,
               officer: Officer = allow(*REVIEWERS)) -> dict[str, Any]:
    """What is known about one call, and whether its line times were measured."""
    async with scoped(request, officer) as s:
        row = await s.get(Call, call_id)
        if row is None:
            # Another prison's call looks the same as one that does not exist.
            await audit.append(s, officer.id, "access_refused", f"call:{call_id}",
                               {"action": "call_open", "status": 404})
        else:
            run = await s.scalar(select(Transcript).where(Transcript.call_id == call_id,
                                                          Transcript.is_current))
            timing: dict[str, int] = {}
            if run is not None:
                timing = {k: v for k, v in (await s.execute(
                    select(TranscriptSegment.timing, func.count())
                    .where(TranscriptSegment.transcript_id == run.id)
                    .group_by(TranscriptSegment.timing))).all()}
            states = await tally(s, "status", "alerts", "call_id = :c", c=call_id)
            await audit.append(s, officer.id, "call_open", f"call:{call_id}")
    if row is None:
        raise ApiError(404, NOT_FOUND)
    name = (await names_of(request, [row.id])).get(row.id)
    return {**call_row(row, run, sum(states.values()), sum(states.get(k, 0) for k in OPEN), name),
            "noticePlayedAt": iso(row.notice_played_at),
            "timing": None if not timing else "estimated" if "estimated" in timing
            else "provider"}


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=100),
                 source: Source | None = None, language: str | None = Query(None, max_length=20),
                 first: date | None = Query(None, alias="from"),
                 last: date | None = Query(None, alias="to"),
                 limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=5000),
                 officer: Officer = allow(*REVIEWERS)) -> dict[str, Any]:
    """Lines that contain these characters, or a name that sounds like them in Latin, Hindi or
    Kannada letters, in this prison's current transcripts. `match` says which it was. The audit log records that a search was made, never the words."""
    words = " ".join(q.split())
    if len(words) < 2:
        raise ApiError(422, "Write at least 2 characters.")
    start, end = day_range(first, last)
    says_it = TranscriptSegment.text.icontains(words, autoescape=True)
    if sound := pattern(words):
        says_it = or_(says_it, TranscriptSegment.text.regexp_match(sound, flags="i"))
    query = (select(TranscriptSegment, Call.id, Call.source, Call.started_at)
             .join(Transcript, Transcript.id == TranscriptSegment.transcript_id)
             .join(Call, Call.id == Transcript.call_id)
             .where(Transcript.is_current, Call.monitored,
                    says_it))
    if source:
        query = query.where(Call.source == source)
    if language:
        query = query.where(TranscriptSegment.lang == language)
    if start:
        query = query.where(Call.started_at >= start)
    if end:
        query = query.where(Call.started_at < end)
    async with scoped(request, officer) as s:
        rows = (await s.execute(query.order_by(
            Call.started_at.desc(), Call.id, TranscriptSegment.segment_index)
            .offset(offset).limit(limit + 1))).all()
        await audit.append(s, officer.id, "transcript_search", f"prison:{officer.prison_id}",
                           {"length": len(words), "count": min(len(rows), limit),
                            "calls": sorted({str(r[1]) for r in rows[:limit]})})
    names = await names_of(request, list({r[1] for r in rows[:limit] if r[2] == "upload"}))
    return {"results": [{
        "callId": str(number), "fileName": names.get(number),
        "match": "letters" if words.lower() in g.text.lower() else "sound",
        "marks": [{"start": a, "end": b} for a, b in marks(words, g.text)], "source": kind, "startedAt": iso(at), "segmentId": str(g.id),
        "startMs": g.start_time_ms, "timing": g.timing, "channel": g.channel,
        "speaker": g.speaker_label, "language": g.lang, "text": g.text}
        for g, number, kind, at in rows[:limit]],
        "nextOffset": offset + limit if len(rows) > limit else None}


# Reports

Group = Literal["day", "week", "month"]


def report_days(first: date, last: date) -> tuple[datetime, datetime]:
    if (last - first).days >= MAX_DAYS:
        raise ApiError(422, "Choose a period of one year or less.")
    start, end = day_range(first, last)
    assert start and end
    return start, end


def periods(first: date, last: date, group: Group) -> list[date]:
    """The first day of every day, week (from Monday) or month in the report."""
    day = first
    if group == "week":
        day -= timedelta(days=day.weekday())
    elif group == "month":
        day = day.replace(day=1)
    found = []
    while day <= last:
        found.append(day)
        if group == "month":
            day = (day + timedelta(days=32)).replace(day=1)
        else:
            day += timedelta(days=7 if group == "week" else 1)
    return found


def period_of(column: str) -> str:
    return f"to_char(date_trunc(:g, {column} AT TIME ZONE '{ZONE}'), 'YYYY-MM-DD')"


async def build_report(s: AsyncSession, first: date, last: date, group: Group) -> dict[str, Any]:
    """Alerts and incidents count by when they were raised, calls by when they took place."""
    start, end = report_days(first, last)
    p: dict[str, Any] = {"a": start, "b": end}
    raised = "created_at >= :a AND created_at < :b"
    held = "c.started_at >= :a AND c.started_at < :b"
    recordings = await one(s, f"{RECORDINGS} AND {held}", **p)
    live = await one(s, f"""SELECT count(*) AS total, count(*) FILTER (WHERE NOT monitored)
        AS private, count(*) FILTER (WHERE {ANALYSED}) AS analysed
        FROM calls c WHERE c.source = 'live' AND {held}""", **p)
    status = await tally(s, "status", "alerts", raised, **p)
    waits = await one(s, f"""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY
            extract(epoch FROM acknowledged_at - created_at)::float8 / 60) AS taken,
        count(acknowledged_at) AS taken_n,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY
            extract(epoch FROM closed_at - created_at)::float8 / 60) AS decided,
        count(closed_at) AS decided_n FROM alerts WHERE {raised}""", **p)
    alerts = await tally(s, period_of("created_at"), "alerts", raised, g=group, **p)
    analysed = await tally(s, period_of("c.started_at"), "calls c",
                           f"c.source = 'upload' AND {held} AND {ANALYSED}", g=group, **p)

    def wait(value: Any, n: int) -> dict[str, Any]:
        return {"medianMinutes": None if value is None else round(float(value), 2), "from": n}

    return {
        "from": first.isoformat(), "to": last.isoformat(), "groupBy": group, "timeZone": ZONE,
        "recordings": recordings, "liveCalls": live,
        "alerts": {
            "total": sum(status.values()), "pending": sum(status.get(k, 0) for k in OPEN),
            "bySource": await tally(s, "source", "alerts", raised, **p),
            "byCategory": await tally(s, "category", "alerts", raised, **p),
            "bySeverity": await tally(s, "severity", "alerts", raised, **p),
            "byStatus": status,
            "byDecision": await tally(s, "assessment", "alerts",
                                      f"{raised} AND assessment IS NOT NULL", **p)},
        "incidents": {"byStatus": await tally(s, "status", "incidents", raised, **p)},
        "response": {"acknowledge": wait(waits["taken"], waits["taken_n"]),
                     "decide": wait(waits["decided"], waits["decided_n"])},
        "series": [{"start": (k := day.isoformat()), "alerts": alerts.get(k, 0),
                    "analysed": analysed.get(k, 0)} for day in periods(first, last, group)]}


REPORTERS = ("supervisor", "auditor")


@router.get("/reports")
async def report(request: Request, first: date = Query(alias="from"),
                 last: date = Query(alias="to"), group: Group = Query("day", alias="groupBy"),
                 officer: Officer = allow(*REPORTERS)) -> dict[str, Any]:
    async with scoped(request, officer) as s:
        found = await build_report(s, first, last, group)
        await audit.append(s, officer.id, "report_open", f"prison:{officer.prison_id}",
                           {"from": first.isoformat(), "to": last.isoformat(), "groupBy": group})
    return found


class Export(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first: date = Field(alias="from")
    last: date = Field(alias="to")
    groupBy: Group = "day"
    kind: Literal["alerts", "summary", "print"]


def cell(value: Any) -> str:
    """A spreadsheet would run a cell that starts with one of these as a formula."""
    word = "" if value is None else str(value)
    return f"'{word}" if word.startswith(("=", "+", "-", "@", "\t", "\r")) else word


def to_csv(rows: list[list[Any]]) -> str:
    out = io.StringIO()
    csv.writer(out).writerows([[cell(v) for v in row] for row in rows])
    return "\ufeff" + out.getvalue()  # the mark makes Excel read Kannada and Hindi


def local(value: datetime | None) -> str:
    return value.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S") if value else ""


def summary_rows(r: dict[str, Any]) -> list[list[Any]]:
    a = r["alerts"]
    rows: list[list[Any]] = [
        ["Section", "Measure", "Value"], ["Report", "From (India time)", r["from"]],
        ["Report", "To (India time)", r["to"]],
        ["Report", "Note", "AI findings are preliminary. Decisions are made by officers."]]
    rows += [["Recordings", k, v] for k, v in r["recordings"].items()]
    rows += [["Live calls", k, v] for k, v in r["liveCalls"].items()]
    rows += [["Alerts", "total", a["total"]], ["Alerts", "pending", a["pending"]]]
    for title, name in (("Alerts by source", "bySource"), ("AI category", "byCategory"),
                        ("Severity set by rules", "bySeverity"), ("Alert status", "byStatus"),
                        ("Officer decision", "byDecision")):
        rows += [[title, k, v] for k, v in sorted(a[name].items())]
    rows += [["Incident status", k, v] for k, v in sorted(r["incidents"]["byStatus"].items())]
    for name, label in (("acknowledge", "taken up"), ("decide", "decided")):
        rows.append(["Response", f"Median minutes until {label}",
                     r["response"][name]["medianMinutes"]])
        rows.append(["Response", f"Alerts {label}", r["response"][name]["from"]])
    rows += [[f"Alerts by {r['groupBy']}", x["start"], x["alerts"]] for x in r["series"]]
    return rows


@router.post("/reports/export")
async def export(body: Export, request: Request,
                 officer: Officer = allow(*REPORTERS)) -> Response:
    """A CSV file, or `print`: only the record that the report was printed. An auditor
    gets no officer names and no remarks. Nothing leaves unless the entry is saved."""
    start, end = report_days(body.first, body.last)
    named = officer.role == "supervisor"
    rows: list[list[Any]] = []
    async with scoped(request, officer) as s:
        if body.kind == "summary":
            rows = summary_rows(await build_report(s, body.first, body.last, body.groupBy))
        elif body.kind == "alerts":
            taker = select(OfficerRow.id, OfficerRow.name).subquery()
            found = (await s.execute(
                select(Alert, taker.c.name).outerjoin(taker, taker.c.id == Alert.assigned_to)
                .where(Alert.created_at >= start, Alert.created_at < end)
                .order_by(Alert.created_at, Alert.id).limit(EXPORT_LIMIT + 1))).all()
            if len(found) > EXPORT_LIMIT:
                raise ApiError(422, f"More than {EXPORT_LIMIT} alerts. Choose a shorter period.",
                               code="too_many")
            rows = [["Alert", "Call", "Raised (IST)", "Source", "AI category", "Severity",
                     "Position in call (s)", "Status", "Taken up (IST)", "Officer decision",
                     "Decided (IST)", *(["Assigned to", "Reason"] if named else [])]]
            rows += [[a.id, a.call_id, local(a.created_at),
                      "AI finding" if a.source == "ai" else "Help button", a.category,
                      a.severity, "" if a.start_ms is None else a.start_ms // 1000, a.status,
                      local(a.acknowledged_at), a.assessment, local(a.closed_at),
                      *([name, a.closure_reason] if named else [])] for a, name in found]
        await audit.append(s, officer.id, "report_export", f"prison:{officer.prison_id}", {
            "kind": body.kind, "from": body.first.isoformat(), "to": body.last.isoformat(),
            "rows": max(0, len(rows) - 1), "names": named and body.kind == "alerts"})
    if body.kind == "print":
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    name = f"vigilvoice-{body.kind}-{body.first}-to-{body.last}.csv"
    return Response(to_csv(rows), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# People, accounts and settings

@router.get("/people")
async def people(request: Request, q: str = Query("", max_length=100),
                 officer: Officer = allow("monitor", "supervisor", "admin")) -> dict[str, Any]:
    """Prisoners and approved contacts to choose from. Read only."""
    query = select(Inmate).order_by(Inmate.prisoner_no).limit(51)
    if words := q.strip():
        query = query.where(Inmate.prisoner_no.icontains(words, autoescape=True)
                            | Inmate.name.icontains(words, autoescape=True))
    async with scoped(request, officer) as s:
        found = list(await s.scalars(query))
        contacts = list(await s.scalars(select(ApprovedContact).where(
            ApprovedContact.inmate_id.in_([i.id for i in found[:50]]))
            .order_by(ApprovedContact.relation, ApprovedContact.id)))
        await audit.append(s, officer.id, "inmate_names_viewed", f"prison:{officer.prison_id}",
                           {"inmates": [str(i.id) for i in found[:50]]})
    return {"more": len(found) > 50, "people": [{
        "inmateId": str(i.id), "prisonerNo": i.prisoner_no, "name": i.name,
        "contacts": [{"contactId": str(c.id), "relation": c.relation,
                      "phoneEnding": c.phone_e164[-4:], "privileged": c.privileged,
                      "verified": c.verified_at is not None}
                     for c in contacts if c.inmate_id == i.id]} for i in found[:50]]}


# Rights that the optional migration backend/proposals/dashboard_access.py gives.
CAN_SWITCH = "SELECT has_column_privilege('officers', 'active', 'UPDATE')"
AUDIT_FUNCTION = "dashboard_audit(bigint,integer,timestamptz,timestamptz,text,text,text)"
CAN_AUDIT = (f"SELECT coalesce(has_function_privilege(to_regprocedure('{AUDIT_FUNCTION}')::oid, "
             "'EXECUTE'), false)")


def not_migrated(what: str) -> ApiError:
    return ApiError(503, f"{what} needs a database change that is not applied yet.",
                    code="needs_migration")


@router.get("/officers")
async def officers(request: Request, officer: Officer = allow("admin")) -> dict[str, Any]:
    async with scoped(request, officer) as s:
        rows = list(await s.scalars(select(OfficerRow).where(
            OfficerRow.prison_id == officer.prison_id).order_by(OfficerRow.staff_no)))
        can = bool(await s.scalar(text(CAN_SWITCH)))
        await audit.append(s, officer.id, "officers_list", f"prison:{officer.prison_id}")
    return {"canChange": can, "officers": [{
        "officerId": str(o.id), "staffNo": o.staff_no, "name": o.name, "role": o.role,
        "active": o.active} for o in rows]}


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool
    reason: str = Field(max_length=500)


@router.post("/officers/{officer_id}/active")
async def switch(officer_id: UUID, body: Switch, request: Request,
                 officer: Officer = allow("admin")) -> dict[str, Any]:
    """Open or close an account. It takes effect at the officer's next request."""
    reason = body.reason.strip()
    if len(reason) < 3:
        raise ApiError(422, "Write a reason of at least 3 characters.")
    if str(officer_id) == officer.id:
        raise ApiError(409, "You cannot change your own account.", code="own_account")
    async with scoped(request, officer) as s:
        if not await s.scalar(text(CAN_SWITCH)):
            raise not_migrated("Changing accounts")
        # One change at a time, so two administrators cannot close each other's account.
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:p, 6))"),
                        {"p": officer.prison_id})
        if not await s.scalar(select(OfficerRow.active).where(
                OfficerRow.id == UUID(officer.id))):
            raise ApiError(401, "Sign in again")
        row = await s.scalar(select(OfficerRow).where(
            OfficerRow.id == officer_id, OfficerRow.prison_id == officer.prison_id))
        if row is None:
            raise ApiError(404, NOT_FOUND)
        if row.active == body.active:
            raise ApiError(409, "The account is already in this state.", code="no_change")
        await s.execute(update(OfficerRow).where(OfficerRow.id == officer_id)
                        .values(active=body.active))
        left = await s.scalar(select(func.count()).select_from(Alert).where(
            Alert.assigned_to == officer_id, Alert.status.in_(OPEN)))
        await audit.append(s, officer.id, "officer_activated" if body.active
                           else "officer_deactivated", f"officer:{officer_id}",
                           {"reason": reason})
    return {"officerId": str(officer_id), "active": body.active, "openAlerts": left}


@router.get("/settings")
async def settings(request: Request,
                   officer: Officer = allow("supervisor", "admin")) -> dict[str, Any]:
    """How this service is set up, and the monitoring orders in use. No secrets."""
    cfg = request.app.state.settings
    async with scoped(request, officer) as s:
        orders = await many(s, """SELECT authority_ref AS reference, count(*) AS calls,
            min(started_at) AS first, max(started_at) AS last FROM calls
            WHERE authority_ref IS NOT NULL GROUP BY 1 ORDER BY 4 DESC LIMIT 100""")
        register = await authorization.has_register(s)
        reader = bool(await s.scalar(text(CAN_AUDIT)))
        await audit.append(s, officer.id, "settings_open", f"prison:{officer.prison_id}")
    return {
        "settings": {
            "environment": cfg.app_env, "developmentSignIn": cfg.dev_auth,
            "passwordSignIn": hasattr(auth, "signed_in"),
            "recordedTranscription": switched_on(cfg, "file"),
            "recordedModel": model_of(cfg, "file"),
            "liveTranscription": switched_on(cfg, "live"), "liveModel": model_of(cfg, "live"),
            "detection": switched_on(cfg, "detection"),
            "detectionModel": model_of(cfg, "detection"),
            "fallbackProvider": cfg.ai_fallback_provider or None,
            "maxUploadMb": cfg.max_upload_bytes // (1024 * 1024),
            "maxCallMinutes": cfg.live_max_minutes,
            "sessionIdleMinutes": getattr(cfg, "session_idle_minutes", None)},
        "security": [c.model_dump() for c in posture.controls(
            cfg, request.app.state.uploads.store.ring is not None, register, reader)],
        "authorities": [{"reference": o["reference"], "calls": o["calls"],
                         "firstUsed": iso(o["first"]), "lastUsed": iso(o["last"])}
                        for o in orders]}


# What was done, and by whom

@router.get("/activity")
async def activity(request: Request, about: Literal["alert", "incident"] | None = None,
                   by: UUID | None = None, action: str | None = Query(None, max_length=40),
                   first: date | None = Query(None, alias="from"),
                   last: date | None = Query(None, alias="to"),
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=20_000),
                   officer: Officer = allow(*REPORTERS)) -> dict[str, Any]:
    """Officers' acts on alerts and incidents. An auditor sees that a remark exists,
    not its words, as a remark may repeat what was said on a call."""
    start, end = day_range(first, last)
    where, p = ["true"], {"n": limit + 1, "skip": offset}
    for sql, name, value in (("x.about = :about", "about", about),
                             ("x.officer_id = :by", "by", by),
                             ("x.action = :action", "action", action),
                             ("x.created_at >= :a", "a", start), ("x.created_at < :b", "b", end)):
        if value is not None:
            where.append(sql)
            p[name] = value  # type: ignore[assignment]
    async with scoped(request, officer) as s:
        rows = await many(s, f"""SELECT x.*, o.name FROM ({HISTORY}) x
            JOIN officers o ON o.id = x.officer_id WHERE {' AND '.join(where)}
            ORDER BY x.created_at DESC, x.about, x.id DESC LIMIT :n OFFSET :skip""", **p)
        names = await many(s, f"""SELECT DISTINCT o.id, o.name FROM ({HISTORY}) x
            JOIN officers o ON o.id = x.officer_id ORDER BY o.name""")
        await audit.append(s, officer.id, "activity_open", f"prison:{officer.prison_id}",
                           {"count": min(len(rows), limit)})
    return {"activity": [act(r, officer.role == "supervisor") for r in rows[:limit]],
            "officers": [{"officerId": str(n["id"]), "name": n["name"]} for n in names],
            "nextOffset": offset + limit if len(rows) > limit else None}


@router.get("/audit")
async def audit_log(request: Request, action: str | None = Query(None, max_length=60),
                    by: str | None = Query(None, max_length=80),
                    about: str | None = Query(None, max_length=80),
                    first: date | None = Query(None, alias="from"),
                    last: date | None = Query(None, alias="to"),
                    limit: int = Query(50, ge=1, le=200), before: int | None = Query(None, ge=1),
                    officer: Officer = allow("auditor")) -> dict[str, Any]:
    """The audit log of this prison, newest first. Read only, and itself audited."""
    start, end = day_range(first, last)
    async with scoped(request, officer) as s:
        if not await s.scalar(text(CAN_AUDIT)):
            raise not_migrated("Reading the audit log")
        if by:  # a staff number, or the actor as the log holds it
            by = str(await s.scalar(select(OfficerRow.id).where(
                OfficerRow.staff_no == by, OfficerRow.prison_id == officer.prison_id)) or by)
        rows = await many(s, """SELECT a.*, o.name, o.staff_no FROM dashboard_audit(
            CAST(:before AS bigint), CAST(:n AS integer), CAST(:a AS timestamptz),
            CAST(:b AS timestamptz), CAST(:action AS text), CAST(:by AS text),
            CAST(:about AS text)) a LEFT JOIN officers o ON o.id::text = a.actor
            ORDER BY a.seq DESC""", before=before, n=limit + 1, a=start, b=end,
                          action=action or None, by=by or None, about=about or None)
        newest = (await s.execute(text("SELECT seq, hash FROM audit_log ORDER BY seq DESC "
                                       "LIMIT 1"))).mappings().first()
        await audit.append(s, officer.id, "audit_read", f"prison:{officer.prison_id}",
                           {"count": min(len(rows), limit)})
    return {"entries": [{
        "seq": r["seq"], "at": iso(r["at"]), "actor": r["actor"], "actorName": r["name"],
        "staffNo": r["staff_no"], "action": r["action"], "object": r["object"],
        "detail": r["detail"]} for r in rows[:limit]],
        "nextBefore": rows[limit - 1]["seq"] if len(rows) > limit else None,
        "newest": {"seq": newest["seq"], "hash": newest["hash"]} if newest else None}


# The services

State = Literal["running", "degraded", "offline", "unknown"]


def service(name: str, state: State, detail: str, last: datetime | None = None
            ) -> dict[str, Any]:
    return {"name": name, "state": state, "detail": detail, "lastActivityAt": iso(last)}


async def answers(url: str) -> bool:
    """One small HTTP request to the call server."""
    parts = urlsplit(url)
    secure = parts.scheme in ("wss", "https")
    writer = None
    try:
        async with asyncio.timeout(2):
            reader, writer = await asyncio.open_connection(
                parts.hostname, parts.port or (443 if secure else 80), ssl=secure or None)
            writer.write(f"GET / HTTP/1.1\r\nHost: {parts.hostname}\r\n"
                         "Connection: close\r\n\r\n".encode())
            await writer.drain()
            return (await reader.readline()).startswith((b"HTTP/1.1 200", b"HTTP/1.0 200"))
    except (OSError, TimeoutError, ValueError):
        return False
    finally:
        if writer is not None:
            writer.close()


RECENT = timedelta(minutes=5)


@router.get("/health")
async def health(request: Request, officer: Officer = allow(*ANYONE)) -> dict[str, Any]:
    """Only what can be observed now. The detection worker makes its own jobs, so a finished
    transcript without one counts as waiting too. Without a heartbeat (heartbeat.py) a
    worker is never `running`."""
    cfg = request.app.state.settings
    begun = time.monotonic()
    async with database():
        workers, now, beat = await ApiLive(request.app.state.sessions).health(cfg.worker_stale_s)
    took = round((time.monotonic() - begun) * 1000)
    async with scoped(request, officer) as s:
        w = await one(s, """SELECT
            (SELECT count(*) FROM calls WHERE source='upload'
               AND status IN ('queued','transcribing')) AS uploads,
            (SELECT max(t.updated_at) FROM transcripts t JOIN calls c ON c.id = t.call_id
               WHERE c.source='upload') AS upload_at,
            (SELECT count(*) FROM transcripts t JOIN calls c ON c.id = t.call_id
               WHERE c.source='upload' AND t.status='failed'
               AND t.updated_at > now() - interval '5 minutes') AS upload_failed,
            (SELECT count(*) FROM detection_jobs WHERE status IN ('queued','running')
               AND greatest(next_attempt_at, coalesce(lease_until, next_attempt_at))
                   < now() - interval '2 minutes')
            + (SELECT count(*) FROM transcripts t JOIN calls c ON c.id = t.call_id
               WHERE t.is_current AND t.status IN ('completed','partial') AND c.monitored
               AND t.completed_at < now() - interval '2 minutes'
               AND EXISTS (SELECT 1 FROM transcript_segments g WHERE g.transcript_id = t.id)
               AND NOT EXISTS (SELECT 1 FROM detection_jobs j
                               WHERE j.transcript_id = t.id AND j.kind = 'full')) AS overdue,
            (SELECT max(finished_at) FROM detection_jobs) AS detected_at,
            (SELECT count(*) FROM detection_jobs WHERE status='failed'
               AND finished_at > now() - interval '5 minutes') AS detect_failed,
            (SELECT max(finished_at) FROM voice_emotions) AS heard_at,
            (SELECT count(*) FROM voice_emotions WHERE status='failed'
               AND finished_at > now() - interval '5 minutes') AS heard_failed,
            (SELECT count(*) FROM voice_emotions WHERE status IN ('queued','running')
               AND greatest(next_attempt_at, coalesce(lease_until, next_attempt_at))
                   < now() - interval '10 minutes') AS heard_late,
            (SELECT max(opened_at) FROM transcription_streams) AS stream_at,
            (SELECT count(*) FROM transcription_streams WHERE status='failed'
               AND opened_at > now() - interval '5 minutes') AS stream_failed,
            (SELECT count(*) FROM transcription_streams WHERE status<>'failed'
               AND opened_at > now() - interval '5 minutes') AS stream_ok""")
    livekit = await answers(cfg.livekit_url) if cfg.livekit_url else None

    def recent(at: datetime | None) -> bool:
        return at is not None and now - at < RECENT

    def worker(name: str, kind: str, at: datetime | None, late: int, failed: int,
               more: str = "") -> dict[str, Any]:
        """Running needs a heartbeat. Recent work alone shows that it ran, not that it runs."""
        beat = latest(cfg.state_path, kind, cfg.worker_stale_s)
        moment = datetime.now(UTC)
        alive = beat is not None and beat.alive(moment, cfg.worker_stale_s)
        state: State
        if beat is not None and not alive and at is not None and at > beat.at:
            beat = None  # another one, started without a heartbeat, worked after it
        if alive and beat is not None and beat.fault:
            state, said = "degraded", explain(beat.fault)
        elif alive:
            state = "degraded" if late or failed else "running"
            said = (f"{late} overdue." if late else f"{failed} failed in the last 5 minutes."
                    if failed else "Heartbeat received.")
        elif beat is not None:
            state, said = "offline", "It was stopped." if beat.stopped else "Its heartbeat ended."
            if late:
                said += f" {late} overdue."
        elif late or failed:
            state = "degraded"
            said = (f"{late} overdue. It may not be running." if late
                    else f"{failed} failed in the last 5 minutes.")
        else:
            state = "unknown"
            said = ("It worked in the last 5 minutes, but sends no heartbeat." if recent(at)
                    else "No heartbeat, and no work in the last 5 minutes.")
        return service(name, state, f"{said} {more}".strip(), at)

    file_on = switched_on(cfg, "file")
    waiting = f"{w['uploads']} waiting." if w["uploads"] else "None waiting."
    if not file_on:
        upload = service("Upload worker", "offline",
                         f"Transcription of recordings is switched off. {waiting}",
                         w["upload_at"])
    else:
        upload = worker("Upload worker", "upload", w["upload_at"], 0, w["upload_failed"], waiting)
    if not switched_on(cfg, "detection"):
        detection = service("Detection worker", "offline", "Switched off in the settings.",
                            w["detected_at"])
    else:
        detection = worker("Detection worker", "detection", w["detected_at"], w["overdue"],
                           w["detect_failed"])
    if not cfg.emotion_enabled:
        voices = service("Voice emotion worker", "offline", "Switched off in the settings.",
                         w["heard_at"])
    else:
        voices = worker("Voice emotion worker", "emotion", w["heard_at"], w["heard_late"],
                        w["heard_failed"])
    if not switched_on(cfg, "live"):
        speech = service("Live transcription", "offline", "Switched off in the settings.",
                         w["stream_at"])
    elif w["stream_failed"] or w["stream_ok"]:
        speech = service("Live transcription", "degraded" if w["stream_failed"] else "running",
                         f"{w['stream_failed']} sessions failed in the last 5 minutes."
                         if w["stream_failed"] else "Used in the last 5 minutes.", w["stream_at"])
    else:
        speech = service("Live transcription", "unknown", "Not used in the last 5 minutes.",
                         w["stream_at"])
    capture = latest(cfg.state_path, "live", cfg.worker_stale_s)
    if switched_on(cfg, "live") and capture and capture.fault and capture.alive(
            datetime.now(UTC), cfg.worker_stale_s):
        speech = service("Live transcription", "degraded", explain(capture.fault), w["stream_at"])
    return {"checkedAt": iso(datetime.now(UTC)), "services": [
        service("API", "running", "It answered this request.", now),
        service("Database", "running" if took < 1000 else "degraded",
                f"Answered in {took} ms.", now),
        service("Call server (LiveKit)", "running" if livekit else "offline",
                "Answered now." if livekit else "Not set up." if livekit is None
                else "It did not answer.", now if livekit else None),
        service("Live capture worker", "running" if workers else "offline",
                f"{len(workers)} sending heartbeats." if workers else "No heartbeat.", beat),
        speech, upload, detection, voices]}
