"""May this call be recorded and analysed? If that is not certain, the answer is no.

A call is monitored only if the contact is verified, is not marked privileged, and nothing
on record suggests that the mark is missing. Where something does, the call is connected as
a private one: a person may still speak to a lawyer whose entry was filled in wrongly, and
nothing is recorded. The reason goes into the audit log, so that staff can correct the entry.

The answer is asked for again when each notice is recorded and every few seconds during the
call (live.py). If it has become no, or cannot be found out, the call is ended.

PROPOSED: the words in LEGAL. The department must approve how contacts are classified
(CONTACT_POLICY_REF); without that, production refuses monitored calls.

The register of monitoring orders is a proposed migration, proposals/monitoring_authority.py.
Until it is applied an order is only a text that an officer types, and cannot be revoked.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ApprovedContact, Call, LiveSession

LEGAL = re.compile(
    r"\b(advocate|lawyer|attorney|counsel|solicitor|barrister|legal|vakil|vakeel|vakalat\w*"
    r"|nalsa|slsa|dlsa|court|judge|magistrate|human rights)s?\b"
    r"|वकील|अधिवक्ता|न्याय|कानूनी|ವಕೀಲ|ನ್ಯಾಯ|ಕಾನೂನು", re.IGNORECASE)

Reason = Literal["ordinary", "privileged", "classification_missing", "classification_conflict"]


@dataclass(frozen=True)
class Decision:
    monitored: bool
    reason: Reason


def digits(phone: str) -> str:
    """The subscriber's number, however the country code and spaces were written."""
    return re.sub(r"\D", "", phone)[-10:]


def classify(contact: ApprovedContact, privileged_numbers: Collection[str]) -> Decision:
    """`privileged_numbers`: digits() of every privileged contact in the prison."""
    if contact.privileged is not False:  # true, or not known
        return Decision(False, "privileged")
    if not contact.relation.strip():
        return Decision(False, "classification_missing")
    if LEGAL.search(contact.relation) or digits(contact.phone_e164) in privileged_numbers:
        return Decision(False, "classification_conflict")
    return Decision(True, "ordinary")


async def privileged_numbers(s: AsyncSession) -> set[str]:
    """Of the prison set for this transaction."""
    return {digits(p) for p in await s.scalars(
        select(ApprovedContact.phone_e164).where(ApprovedContact.privileged))}


async def has_register(s: AsyncSession) -> bool:
    return bool(await s.scalar(text(
        "SELECT to_regclass('public.monitoring_authorities') IS NOT NULL")))


async def authority_problem(s: AsyncSession, reference: str | None) -> str | None:
    """Why this order does not permit monitoring now, as a code. None: it does."""
    if not (reference or "").strip():
        return "no_authority"
    if not await has_register(s):
        return None  # nothing to compare it with: see posture.py, which says so
    row = (await s.execute(text(
        "SELECT revoked_at IS NOT NULL AS revoked, now() >= valid_from "
        "AND (valid_until IS NULL OR now() < valid_until) AS current "
        "FROM monitoring_authorities WHERE lower(reference) = lower(:r)"),
        {"r": (reference or "").strip()})).first()
    if row is None:
        return "authority_unknown"
    return "authority_revoked" if row.revoked else None if row.current else "authority_expired"


async def withdrawn(s: AsyncSession, live: LiveSession) -> str | None:
    """Why a monitored call that is open may not go on, or None."""
    call = await s.get(Call, live.call_id, populate_existing=True)
    if call is None or call.contact_id is None:
        return "authorization_withdrawn"
    contact = await s.get(ApprovedContact, call.contact_id, populate_existing=True)
    if contact is None or contact.verified_at is None \
            or not classify(contact, await privileged_numbers(s)).monitored:
        return "authorization_withdrawn"
    return await authority_problem(s, call.authority_ref) and "authorization_withdrawn"
