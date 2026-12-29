"""One-time database setup, run as the owner.

    python -m vigilvoice.setup_db                      # create the two app roles
    python -m vigilvoice.setup_db --dev-officer TEST-1 --prison prison-a
    python -m vigilvoice.setup_db --dev-inmate P-1 --officer TEST-1 [--privileged]

Role names and passwords come from DATABASE_URL and WORKER_DATABASE_URL, so no
password is written in code or in a migration.
"""

import argparse
import asyncio

from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url

from .config import Settings
from .db import API_ROLE, WORKER_ROLE, make_engine, make_sessions, transaction
from .models import ApprovedContact, Inmate, Officer

async def create_roles(cfg: Settings) -> None:
    """Create missing roles. An existing role and its password are left alone."""
    engine = make_engine(cfg.migration_database_url)
    async with engine.begin() as connection:
        for role, url in ((API_ROLE, cfg.database_url), (WORKER_ROLE, cfg.worker_database_url)):
            parsed = make_url(url)
            if parsed.username != role or not parsed.password:
                raise SystemExit(f"The URL for {role} must use that user and a password.")
            if await connection.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}):
                print(f"role {role} already exists")
                continue
            # CREATE ROLE takes no parameters, so PostgreSQL does the quoting.
            statement = await connection.scalar(
                text("SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', "
                     "CAST(:r AS text), CAST(:p AS text))"),
                {"r": role, "p": str(parsed.password)})
            assert statement
            await connection.exec_driver_sql(statement)
            print(f"created role {role}")
    await engine.dispose()


async def add_dev_officer(cfg: Settings, staff_no: str, prison_id: str, role: str) -> None:
    engine = make_engine(cfg.migration_database_url)
    async with transaction(make_sessions(engine)) as s:
        if await s.scalar(select(Officer).where(Officer.staff_no == staff_no)):
            print(f"officer {staff_no} already exists")
        else:
            s.add(Officer(staff_no=staff_no, name="Development officer",
                          role=role, prison_id=prison_id))
            print(f"added {role} {staff_no} in {prison_id}")
    await engine.dispose()


async def add_dev_inmate(cfg: Settings, prisoner_no: str, staff_no: str,
                         privileged: bool) -> None:
    """An invented inmate and contact, verified by a test officer. Prints their IDs."""
    if cfg.app_env != "development":
        raise SystemExit("Set APP_ENV=development to add invented people.")
    engine = make_engine(cfg.migration_database_url)
    async with transaction(make_sessions(engine)) as s:
        officer = await s.scalar(select(Officer).where(Officer.staff_no == staff_no))
        if officer is None:
            raise SystemExit(f"No officer {staff_no}.")
        inmate = await s.scalar(select(Inmate).where(
            Inmate.prison_id == officer.prison_id, Inmate.prisoner_no == prisoner_no))
        if inmate is None:
            inmate = Inmate(prison_id=officer.prison_id, prisoner_no=prisoner_no,
                            name="Invented inmate")
            s.add(inmate)
            await s.flush()
        phone = "+910000000001" if privileged else "+910000000000"  # not real numbers
        contact = await s.scalar(select(ApprovedContact).where(
            ApprovedContact.inmate_id == inmate.id, ApprovedContact.phone_e164 == phone))
        if contact is None:
            contact = ApprovedContact(
                inmate_id=inmate.id, phone_e164=phone, privileged=privileged,
                relation="lawyer (invented)" if privileged else "family (invented)",
                verified_by=officer.id, verified_at=func.now())
            s.add(contact)
            await s.flush()
        print(f"inmateId={inmate.id}\ncontactId={contact.id}")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev-officer", help="staff number of a test officer to add")
    parser.add_argument("--prison", default="prison-a")
    parser.add_argument("--role", default="monitor",
                        choices=["monitor", "supervisor", "auditor", "admin"])
    parser.add_argument("--dev-inmate", help="prisoner number of an invented inmate")
    parser.add_argument("--officer", help="test officer who verified the contact")
    parser.add_argument("--privileged", action="store_true")
    args = parser.parse_args()
    if args.dev_inmate:
        if not args.officer:
            parser.error("--dev-inmate needs --officer")
        asyncio.run(add_dev_inmate(Settings(), args.dev_inmate, args.officer, args.privileged))
    elif args.dev_officer:
        asyncio.run(add_dev_officer(Settings(), args.dev_officer, args.prison, args.role))
    else:
        asyncio.run(create_roles(Settings()))
