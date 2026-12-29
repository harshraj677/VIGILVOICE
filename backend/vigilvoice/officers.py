"""Set an officer's password. For an operator, with the owner's connection.

    python -m vigilvoice.officers set-password STAFF_NO          (asks twice, not echoed)
    python -m vigilvoice.officers set-password STAFF_NO --stdin  (one line, for scripts)

Setting a password unlocks the account and ends every session the officer has. The
API cannot do this: its role may not write password hashes.
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from . import audit
from .config import Settings
from .db import make_engine, make_sessions, transaction
from .models import Officer, OfficerCredential, OfficerSession
from .passwords import WeakPassword, check_strength, hash_password


async def set_password(cfg: Settings, staff_no: str, password: str) -> int:
    """Returns the number of sessions ended."""
    hashed = await asyncio.to_thread(hash_password, password)
    engine = make_engine(cfg.migration_database_url)
    try:
        async with transaction(make_sessions(engine)) as s:
            officer = await s.scalar(select(Officer).where(Officer.staff_no == staff_no))
            if officer is None:
                raise LookupError(f"No officer has staff number {staff_no}.")
            await s.execute(insert(OfficerCredential).values(
                officer_id=officer.id, password_hash=hashed).on_conflict_do_update(
                index_elements=["officer_id"],
                set_={"password_hash": hashed, "failed_attempts": 0, "locked_until": None,
                      "changed_at": func.now()}))
            ended = len((await s.execute(
                update(OfficerSession)
                .where(OfficerSession.officer_id == officer.id,
                       OfficerSession.ended_at.is_(None))
                .values(ended_at=func.now())
                .returning(OfficerSession.token_hash))).all())
            await audit.append(s, "operator", "auth.password_set", f"officer:{officer.id}",
                               {"sessions_ended": ended})
            return ended
    finally:
        await engine.dispose()


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("New password: ")
    if getpass.getpass("Again: ") != first:
        raise WeakPassword("The two passwords differ.")
    return first


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m vigilvoice.officers")
    commands = parser.add_subparsers(dest="command", required=True)
    setter = commands.add_parser("set-password", help="set a password and end the sessions")
    setter.add_argument("staff_no")
    setter.add_argument("--stdin", action="store_true", help="read one line from stdin")
    args = parser.parse_args()
    try:
        password = read_password(args.stdin)
        check_strength(password)
        ended = asyncio.run(set_password(Settings(), args.staff_no, password))
    except (WeakPassword, LookupError) as e:
        sys.exit(str(e))
    print(f"Password set for {args.staff_no}. Sessions ended: {ended}.")


if __name__ == "__main__":
    main()
