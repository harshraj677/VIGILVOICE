"""Module 5: the dashboard's own endpoints. Invented data only."""

import asyncio
import csv
import importlib.util
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import ModuleType
from typing import Any
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from conftest import LOCAL, ROOT, Database, query, run_sql
from vigilvoice.api import create_app
from vigilvoice.config import Settings
from vigilvoice.dashboard_api import cell, periods
from vigilvoice.heartbeat import beating, fault

D = "/v1/dashboard"
MON, SUP, AUD, ADM, OTHER = ({"x-dev-officer": n} for n in
                             ("MON-A", "SUP-A", "AUD-A", "ADM-A", "MON-B"))
WIDE = {"from": "2026-01-01", "to": "2026-12-31"}


@pytest.fixture
def api(cfg: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(cfg), base_url=LOCAL, client=("127.0.0.1", 1)) as client:
        yield client


def officer(db: Database, staff: str) -> str:
    return str(query(db.owner, "SELECT id FROM officers WHERE staff_no=:s", s=staff)[0][0])


def recording(db: Database, prison: str = "prison-a", lines: tuple[str, ...] = (),
              at: str = "2026-03-10T06:00:00+00:00", status: str = "complete",
              analysed: bool = True, lang: str = "en", timing: str = "provider") -> str:
    call, run = str(uuid4()), str(uuid4())
    when = datetime.fromisoformat(at)
    query(db.owner, "INSERT INTO calls(id,source,prison_id,authority_ref,monitored,started_at,"
          "status,failure_reason,failed_at) VALUES (:c,'upload',:p,'ORDER-1',true,:a,:s,"
          "CASE WHEN :s='failed' THEN 'transcription_failed' END,"
          "CASE WHEN :s='failed' THEN now() END)", c=call, p=prison, a=when, s=status)
    if not lines:
        return call
    query(db.owner, "INSERT INTO transcripts(id,call_id,prison_id,version,provider,model_name)"
          " VALUES (:t,:c,:p,1,'test','test')", t=run, c=call, p=prison)
    query(db.owner, "UPDATE transcripts SET status='processing', processing_started_at=now() "
          "WHERE id=:t", t=run)
    for i, line in enumerate(lines):
        query(db.owner, "INSERT INTO transcript_segments(transcript_id,prison_id,segment_index,"
              "start_time_ms,end_time_ms,text,lang,part_index,words,timing) "
              "VALUES (:t,:p,:i,:a,:b,:x,:l,0,'[]',:g)", t=run, p=prison, i=i, a=i * 1000,
              b=i * 1000 + 900, x=line, l=lang, g=timing)
    query(db.owner, "ALTER TABLE transcripts DISABLE TRIGGER USER")
    query(db.owner, "UPDATE transcripts SET status='completed', is_current=true, full_text=:x,"
          "detected_languages=ARRAY[:l], audio_duration_ms=5000, completed_at=now()"
          " WHERE id=:t", t=run, x=" ".join(lines), l=lang)
    query(db.owner, "ALTER TABLE transcripts ENABLE TRIGGER USER")
    if analysed:
        query(db.owner, "ALTER TABLE detection_jobs DISABLE TRIGGER USER")
        query(db.owner, "INSERT INTO detection_jobs(call_id,prison_id,transcript_id,kind,"
              "first_index,last_index,status,provider,model_name,prompt_version,finished_at) "
              "VALUES (:c,:p,:t,'full',0,0,'done','test','test','v1',now())",
              c=call, p=prison, t=run)
        query(db.owner, "ALTER TABLE detection_jobs ENABLE TRIGGER USER")
    return call


def alert(db: Database, call: str, prison: str = "prison-a", **set_: Any) -> str:
    """A help-button alert, put into any state as the owner."""
    a = str(uuid4())
    query(db.owner, "INSERT INTO alerts(id,prison_id,source,source_event_id,call_id,category,"
          "severity,source_at) VALUES (:a,:p,'help_button',:e,:c,'help_request','critical',"
          "now())", a=a, p=prison, e=str(uuid4()), c=call)
    if set_:
        query(db.owner, "ALTER TABLE alerts DISABLE TRIGGER USER")
        query(db.owner, "UPDATE alerts SET " + ", ".join(f"{k}=:{k}" for k in set_)
              + " WHERE id=:a", a=a, **set_)
        query(db.owner, "ALTER TABLE alerts ENABLE TRIGGER USER")
    return a


def actions(db: Database) -> list[str]:
    return [r[0] for r in query(db.owner, "SELECT action FROM audit_log ORDER BY seq")]


# Who may ask

READS = {
    "/me": "msax", "/summary": "msax", "/health": "msax", "/calls": "ms", "/search?q=ab": "ms",
    f"/calls/{uuid4()}": "ms", "/reports?from=2026-01-01&to=2026-01-02": "sa", "/people": "msx",
    "/officers": "x", "/settings": "sx", "/activity": "sa", "/audit": "a"}


@pytest.mark.parametrize("path", READS)
def test_each_role_reaches_only_what_it_may(api: TestClient, db: Database, path: str) -> None:
    for letter, head in (("m", MON), ("s", SUP), ("a", AUD), ("x", ADM)):
        r = api.get(D + path, headers=head)
        assert (r.status_code == 403) == (letter not in READS[path]), (path, letter, r.text)
        assert r.status_code != 500
    assert api.get(D + path).status_code == 401
    assert api.get(D + path, headers={"x-dev-officer": "OFF-A"}).status_code == 401  # inactive
    if len(READS[path]) < 4:
        assert "access_refused" in actions(db)


def test_nothing_is_open_without_development_sign_in(cfg: Settings) -> None:
    app = create_app(cfg.model_copy(update={"dev_auth": False}))
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 1)) as client:
        for path in READS:
            assert client.get(D + path, headers=SUP).status_code in (401, 503)
    with TestClient(create_app(cfg), base_url=LOCAL, client=("10.0.0.9", 1)) as far:
        assert far.get(D + "/me", headers=SUP).status_code == 403


# Totals

def test_an_empty_prison_has_zeros(api: TestClient, db: Database) -> None:
    r = api.get(D + "/summary", headers=MON).json()
    assert r["recordings"] == {"received": 0, "analysed": 0, "failed": 0, "waiting": 0}
    assert r["live"] == {"active": 0, "monitored": 0, "private": 0}
    assert r["alerts"]["today"] == r["alerts"]["pending"] == 0 and r["activity"] == []


def test_totals_come_from_this_prison_only(api: TestClient, db: Database) -> None:
    done = recording(db, lines=("one",))
    recording(db, status="queued")
    recording(db, status="failed")
    recording(db, lines=("two",), analysed=False, status="analysing")
    alert(db, done)
    alert(db, done, status="resolved", assessment="confirmed", closure_reason="seen",
          closed_at=datetime.now(UTC), closed_by=officer(db, "SUP-A"))
    away = recording(db, prison="prison-b", lines=("three",))
    alert(db, away, "prison-b")
    r = api.get(D + "/summary", headers=MON).json()
    assert r["recordings"] == {"received": 4, "analysed": 1, "failed": 1, "waiting": 2}
    assert r["alerts"]["pending"] == 1 and r["alerts"]["today"] == 2
    assert r["alerts"]["todayBySeverity"] == {"critical": 2}
    assert api.get(D + "/summary", headers=OTHER).json()["recordings"]["received"] == 1
    assert api.get(D + "/summary", headers=AUD).json()["activity"] is None  # totals only


# History and search

def test_the_history_filters_and_pages(api: TestClient, db: Database) -> None:
    first = recording(db, lines=("one",), at="2026-03-10T18:29:00+00:00")  # 23:59 in India
    second = recording(db, lines=("ek",), at="2026-03-10T18:31:00+00:00", lang="hi")  # next day
    third = recording(db, status="queued", at="2026-03-12T06:00:00+00:00")
    recording(db, prison="prison-b")

    def ids(**q: Any) -> list[str]:
        r = api.get(D + "/calls", headers=MON, params=q)
        assert r.status_code == 200, r.text
        return [c["callId"] for c in r.json()["calls"]]

    assert ids() == [third, second, first]
    assert ids(**{"from": "2026-03-11", "to": "2026-03-11"}) == [second]
    assert ids(language="hi") == [second] and ids(status="queued") == [third]
    assert ids(transcribed=True) == [second, first] and ids(source="live") == []
    assert ids(number=first[:8]) == [first] and ids(number="%") == []
    page = api.get(D + "/calls", headers=MON, params={"limit": 2}).json()
    assert page["languages"] == ["en", "hi"]
    rest = api.get(D + "/calls", headers=MON, params={"limit": 2, "cursor": page["nextCursor"]})
    assert [c["callId"] for c in rest.json()["calls"]] == [first]
    assert rest.json()["nextCursor"] is None
    for bad in ({"cursor": "x"}, {"from": "2026-03-12", "to": "2026-03-11"}, {"limit": 0}):
        assert api.get(D + "/calls", headers=MON, params=bad).status_code == 422


def test_one_call_and_whether_its_times_were_measured(api: TestClient, db: Database) -> None:
    exact, about = recording(db, lines=("one",)), recording(db, lines=("a",), timing="estimated")
    assert api.get(f"{D}/calls/{exact}", headers=MON).json()["timing"] == "provider"
    r = api.get(f"{D}/calls/{about}", headers=MON)
    assert r.json()["timing"] == "estimated" and r.headers["cache-control"] == "no-store"
    assert api.get(f"{D}/calls/{exact}", headers=OTHER).status_code == 404
    assert actions(db)[-1] == "access_refused"


def test_search_finds_words_in_this_prison_and_never_logs_them(api: TestClient, db: Database
                                                               ) -> None:
    call = recording(db, lines=("Bring the RED bag", "100% sure", "ನಾಳೆ ಬಾ"))
    recording(db, prison="prison-b", lines=("another red bag",))
    r = api.get(D + "/search", headers=MON, params={"q": " red  bag "}).json()
    assert [(x["callId"], x["text"]) for x in r["results"]] == [(call, "Bring the RED bag")]
    assert r["nextOffset"] is None
    assert len(api.get(D + "/search", headers=MON, params={"q": "ನಾಳೆ"}).json()["results"]) == 1
    assert len(api.get(D + "/search", headers=MON, params={"q": "0%"}).json()["results"]) == 1
    assert api.get(D + "/search", headers=MON, params={"q": "__"}).json()["results"] == []
    assert api.get(D + "/search", headers=MON, params={"q": " a "}).status_code == 422
    log = query(db.owner, "SELECT detail::text FROM audit_log WHERE action='transcript_search'")
    assert len(log) == 4 and not any("red" in str(x[0]).lower() for x in log)


# Reports

def test_a_report_counts_by_day_in_india(api: TestClient, db: Database) -> None:
    call = recording(db, lines=("one",))
    raised = datetime(2026, 3, 10, 18, 31, tzinfo=UTC)  # 11 March in India
    alert(db, call, created_at=raised, acknowledged_at=raised + timedelta(minutes=4),
          status="acknowledged", assigned_to=officer(db, "MON-A"), assigned_at=raised)
    r = api.get(D + "/reports", headers=SUP, params={"from": "2026-03-10", "to": "2026-03-12"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(x["start"], x["alerts"], x["analysed"]) for x in body["series"]] == [
        ("2026-03-10", 0, 1), ("2026-03-11", 1, 0), ("2026-03-12", 0, 0)]
    assert body["alerts"]["pending"] == 1 and body["recordings"]["analysed"] == 1
    assert body["response"]["acknowledge"] == {"medianMinutes": 4.0, "from": 1}
    assert body["response"]["decide"] == {"medianMinutes": None, "from": 0}
    for group in ("week", "month"):
        r = api.get(D + "/reports", headers=AUD, params={**WIDE, "groupBy": group})
        assert sum(x["alerts"] for x in r.json()["series"]) == 1
    too_long = {"from": "2025-01-01", "to": "2026-12-31"}
    assert api.get(D + "/reports", headers=SUP, params=too_long).status_code == 422


def test_periods_start_on_mondays_and_first_days() -> None:
    a, b = datetime(2026, 1, 31).date(), datetime(2026, 3, 1).date()
    assert [d.isoformat() for d in periods(a, b, "month")] == [
        "2026-01-01", "2026-02-01", "2026-03-01"]
    assert all(d.weekday() == 0 for d in periods(a, b, "week"))


def test_exports_are_audited_and_hide_names_from_an_auditor(api: TestClient, db: Database
                                                            ) -> None:
    now = datetime.now(UTC)
    alert(db, recording(db), status="dismissed", assessment="false_alarm",
          closure_reason="=1+1", closed_at=now, closed_by=officer(db, "SUP-A"),
          assigned_to=officer(db, "SUP-A"), assigned_at=now, acknowledged_at=now)
    day = (now + timedelta(days=1)).date().isoformat()
    body = {"from": (now - timedelta(days=2)).date().isoformat(), "to": day, "kind": "alerts"}
    r = api.post(D + "/reports/export", headers=SUP, json=body)
    rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert len(rows) == 2 and rows[1][-1] == "'=1+1" and "attachment" in r.headers[
        "content-disposition"]
    r = api.post(D + "/reports/export", headers=AUD, json=body)
    assert "Reason" not in r.text and "1+1" not in r.text and "Assigned" not in r.text
    assert "Officer decision" in api.post(D + "/reports/export", headers=AUD,
                                          json={**body, "kind": "summary"}).text
    assert api.post(D + "/reports/export", headers=AUD,
                    json={**body, "kind": "print"}).status_code == 204
    assert api.post(D + "/reports/export", headers=MON, json=body).status_code == 403
    log = query(db.owner, "SELECT detail->>'kind', detail->>'names' FROM audit_log "
                "WHERE action='report_export' ORDER BY seq")
    assert [tuple(x) for x in log] == [("alerts", "true"), ("alerts", "false"),
                                       ("summary", "false"), ("print", "false")]


def test_formula_cells_are_made_harmless() -> None:
    assert [cell(x) for x in ("=A1", "+1", "-1", "@x", "ok", None, 5)] == [
        "'=A1", "'+1", "'-1", "'@x", "ok", "", "5"]


# Records and accounts

def test_people_show_no_full_number_and_are_audited(api: TestClient, db: Database) -> None:
    i, c = str(uuid4()), str(uuid4())
    query(db.owner, "INSERT INTO inmates(id,prison_id,prisoner_no,name) VALUES "
          "(:i,'prison-a','P-77','Invented')", i=i)
    query(db.owner, "INSERT INTO approved_contacts(id,inmate_id,phone_e164,relation,privileged)"
          " VALUES (:c,:i,'+910000001234','lawyer',true)", c=c, i=i)
    r = api.get(D + "/people", headers=MON, params={"q": "p-7"})
    assert "+91" not in r.text
    assert r.json()["people"][0]["contacts"] == [{
        "contactId": c, "relation": "lawyer", "phoneEnding": "1234", "privileged": True,
        "verified": False}]
    assert api.get(D + "/people", headers=OTHER).json()["people"] == []
    assert "inmate_names_viewed" in actions(db)


def test_settings_hold_no_secret(cfg: Settings, db: Database) -> None:
    secret = "k" * 40
    app = create_app(cfg.model_copy(update={"livekit_url": "ws://127.0.0.1:1",
        "gemini_api_key": type(cfg.gemini_api_key)(secret),
        "livekit_api_key": "key-name", "livekit_api_secret": type(cfg.gemini_api_key)(secret)}))
    recording(db)
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        for path in ("/settings", "/health"):
            r = api.get(D + path, headers=ADM)
            assert r.status_code == 200
            assert secret not in r.text and "key-name" not in r.text and "postgres" not in r.text
        assert api.get(D + "/settings", headers=ADM).json()["authorities"][0]["calls"] == 1


def test_health_never_guesses(api: TestClient, db: Database) -> None:
    query(db.owner, "DELETE FROM live_workers")  # another test's worker may still look alive
    states = {s["name"]: s["state"]
              for s in api.get(D + "/health", headers=MON).json()["services"]}
    assert states["API"] == states["Database"] == "running"
    assert states["Call server (LiveKit)"] == "offline"  # none is set up in this test
    assert states["Live capture worker"] == "offline"
    for name in ("Upload worker", "Detection worker", "Live transcription"):
        assert states[name] in ("unknown", "offline")


def test_health_names_a_refused_key_or_model(cfg: Settings, db: Database) -> None:
    codes = {"live": "auth:401", "detection": "model:404", "upload": "auth:403"}

    async def beat() -> None:
        for kind, code in codes.items():
            async with beating(cfg.state_path, kind, 60):
                fault(kind, code)
        for kind, code in codes.items():  # as the next beat writes it
            path = next((cfg.state_path / "workers").glob(f"{kind}-*.json"))
            path.write_text(json.dumps({"at": datetime.now(UTC).isoformat(), "stopped": False,
                                        "fault": code}))

    asyncio.run(beat())
    on = cfg.model_copy(update={"gemini_live_enabled": True, "gemini_file_enabled": True,
                                "detection_enabled": True})
    with TestClient(create_app(on), base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        services = {s["name"]: s for s in
                    api.get(D + "/health", headers=MON).json()["services"]}
        found = api.get("/v1/live/health", headers=MON).json()["faults"]
    for name, number in (("Live transcription", "401"), ("Detection worker", "404"),
                         ("Upload worker", "403")):
        assert services[name]["state"] == "degraded" and number in json.dumps(services[name])
    assert {f["code"] for f in found} == set(codes.values())
    for path in (cfg.state_path / "workers").glob("*.json"):
        path.unlink()


def test_health_sees_work_nobody_picked_up(cfg: Settings, db: Database) -> None:
    """The detection worker makes its own jobs, so while it is down there is none to be late."""
    on = cfg.model_copy(update={"detection_enabled": True})
    with TestClient(create_app(on), base_url=LOCAL, client=("127.0.0.1", 1)) as api:
        def state() -> str:
            return next(str(s["state"]) for s in
                        api.get(D + "/health", headers=MON).json()["services"]
                        if s["name"] == "Detection worker")
        recording(db, lines=("Hello",), analysed=False)
        assert state() == "unknown"  # finished just now
        query(db.owner, "ALTER TABLE transcripts DISABLE TRIGGER USER")
        query(db.owner, "UPDATE transcripts SET completed_at=now() - interval '3 minutes'")
        query(db.owner, "ALTER TABLE transcripts ENABLE TRIGGER USER")
        assert state() == "degraded"


# The audit log and accounts, without and with the proposed database change

def proposal() -> ModuleType:
    here = list((ROOT / "migrations/versions").glob("*dashboard_access.py"))
    path = here[0] if here else ROOT / "proposals" / "dashboard_access.py"
    spec = importlib.util.spec_from_file_location("dashboard_access", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_proposal(db: Database, step: str) -> None:
    def work(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(proposal(), step)()

    async def go(engine: AsyncEngine) -> None:
        async with engine.begin() as c:
            await c.run_sync(work)

    run_sql(db.owner, go)


def adopted(db: Database) -> bool:
    return bool(query(db.owner, "SELECT count(*) FROM pg_proc WHERE proname='dashboard_audit'"
                      )[0][0])


@pytest.fixture
def changed(db: Database) -> Iterator[Database]:
    """The database with the proposed change, taken back afterwards."""
    if adopted(db):  # it is a real migration here
        yield db
        return
    run_proposal(db, "upgrade")
    try:
        yield db
    finally:
        run_proposal(db, "downgrade")


def test_without_the_change_both_screens_say_so(api: TestClient, db: Database) -> None:
    if adopted(db):
        pytest.skip("the change is a migration here")
    assert api.get(D + "/audit", headers=AUD).json()["code"] == "needs_migration"
    assert api.get(D + "/officers", headers=ADM).json()["canChange"] is False
    r = api.post(f"{D}/officers/{officer(db, 'MON-A')}/active", headers=ADM,
                 json={"active": False, "reason": "left"})
    assert (r.status_code, r.json()["code"]) == (503, "needs_migration")


def test_the_auditor_reads_this_prison_only(api: TestClient, changed: Database) -> None:
    call = recording(changed)
    away = recording(changed, prison="prison-b")
    api.get(f"{D}/calls/{call}", headers=MON)
    api.get(f"{D}/calls/{away}", headers=OTHER)
    api.get(f"{D}/calls/{away}", headers=MON)  # refused, and ours to see
    r = api.get(D + "/audit", headers=AUD)
    assert r.status_code == 200, r.text
    found = [(e["action"], e["object"], e["staffNo"]) for e in r.json()["entries"]]
    assert found == [("access_refused", f"call:{away}", "MON-A"),
                     ("call_open", f"call:{call}", "MON-A")]
    r = api.get(D + "/audit", headers=AUD, params={"action": "call_open", "limit": 1})
    assert [e["object"] for e in r.json()["entries"]] == [f"call:{call}"]
    by: dict[str, str | int] = {"by": "AUD-A", "limit": 1}
    page = api.get(D + "/audit", headers=AUD, params=by).json()
    assert page["entries"][0]["action"] == "audit_read" and page["nextBefore"]
    # The table stays closed and unchangeable for the API's own role.
    for sql in ("SELECT detail FROM audit_log", "DELETE FROM audit_log",
                "UPDATE audit_log SET actor='x'"):
        with pytest.raises(Exception, match="permission denied"):
            query(changed.api, sql)
    assert query(changed.api, "SELECT * FROM dashboard_audit(NULL,10,NULL,NULL,NULL,NULL,NULL)"
                 ) == []  # no prison set
    with pytest.raises(Exception, match="permission denied"):
        query(changed.worker, "SELECT * FROM dashboard_audit(NULL,1,NULL,NULL,NULL,NULL,NULL)")
    for method in ("post", "put", "patch", "delete"):
        assert getattr(api, method)(D + "/audit", headers=AUD).status_code == 405


def test_an_administrator_closes_and_opens_an_account(api: TestClient, changed: Database
                                                      ) -> None:
    mon, away = officer(changed, "MON-A"), officer(changed, "MON-B")

    def switch(who: str, active: bool, head: dict[str, str] = ADM, reason: str = "test") -> Any:
        return api.post(f"{D}/officers/{who}/active", headers=head,
                        json={"active": active, "reason": reason})

    try:
        assert api.get(D + "/me", headers=MON).status_code == 200
        r = switch(mon, False)
        assert r.json() == {"officerId": mon, "active": False, "openAlerts": 0}, r.text
        assert api.get(D + "/me", headers=MON).status_code == 401  # at once
        assert switch(mon, False).status_code == 409
        assert switch(mon, True).status_code == 200
    finally:
        query(changed.owner, "UPDATE officers SET active=true WHERE staff_no='MON-A'")
    assert switch(officer(changed, "ADM-A"), False).json()["code"] == "own_account"
    assert switch(away, False).status_code == 404 and switch(mon, False, SUP).status_code == 403
    assert switch(mon, False, reason=" x ").status_code == 422
    assert [a for a in actions(changed) if a.startswith("officer_")] == [
        "officer_deactivated", "officer_activated"]
    with pytest.raises(Exception, match="another prison"):
        query(changed.api, "UPDATE officers SET active=false WHERE staff_no='MON-B'")
    with pytest.raises(Exception, match="permission denied"):
        query(changed.api, "UPDATE officers SET role='admin' WHERE staff_no='MON-A'")


def test_activity_shows_remarks_to_a_supervisor_and_not_to_an_auditor(
        api: TestClient, db: Database) -> None:
    a = alert(db, recording(db))
    assert api.post(f"/v1/alerts/{a}/acknowledge", headers=MON).status_code == 200
    assert api.post(f"/v1/alerts/{a}/notes", headers=MON,
                    json={"note": "heard on the call"}).status_code == 200
    r = api.get(D + "/activity", headers=SUP).json()
    assert [x["action"] for x in r["activity"]] == ["note", "acknowledged"]
    assert r["activity"][0]["note"] == "heard on the call"
    hidden = api.get(D + "/activity", headers=AUD)
    assert "heard" not in hidden.text and hidden.json()["activity"][0]["hasNote"] is True
    one = api.get(D + "/activity", headers=AUD,
                  params={"action": "note", "by": officer(db, "MON-A")})
    assert len(one.json()["activity"]) == 1
    assert len(api.get(D + "/summary", headers=MON).json()["activity"]) == 2
