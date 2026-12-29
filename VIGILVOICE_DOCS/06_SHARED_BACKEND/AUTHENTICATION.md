# Authentication

*Specification: Sections 4, 8 and 10.*

> **State, 29 December.** Officer sign-in is built on `feature/recorded-audio`, with scrypt instead of Argon2id and without a one-time code. This branch has development sign-in only. See [the Module 06 report](MODULE_06_FINAL_REPORT.md#7-sign-in-and-roles).

## Officers

| Rule | Value |
|---|---|
| Sign-in | Staff number, password (Argon2id) and one-time code |
| Idle timeout | 15 minutes |
| Cookie | `session`, with HttpOnly, Secure and SameSite=Strict |
| Stored | Only the SHA-256 hash of the token |
| Repeated failures | Temporary lockout |

```python
async def find_officer(db: asyncpg.Pool, token: str | None) -> asyncpg.Record | None:
    return await db.fetchrow(
        """SELECT o.* FROM sessions s JOIN officers o ON o.id = s.officer_id
           WHERE s.token_sha256 = $1 AND s.expires_at > now() AND o.active""",
        hashlib.sha256((token or "").encode()).hexdigest())


async def listener(request: Request, session: Annotated[str | None, Cookie()] = None
                   ) -> asyncpg.Record:
    officer = await find_officer(request.app.state.db, session)
    if officer is None:
        raise HTTPException(401, "Sign in again")
    if officer["role"] not in ("monitor", "supervisor"):
        raise HTTPException(403, "Your role cannot open calls")
    return officer


Listener = Annotated[asyncpg.Record, Depends(listener)]
```

`listener` guards everything that touches calls and alerts. Write similar dependencies for auditor and admin routes.

## Still to build

The schema has no columns for password hashes, one-time code secrets, failed attempts or idle time ([G7](../PROJECT_STATUS.md#known-gaps-in-the-specification)). **Proposed:**

- Use at least 32 random bytes for the token, and make a new one at each sign-in.
- Delete the session row on sign-out.
- Move the expiry forward on requests made by the officer. Do not count the WebSocket's own checks, or an unattended dashboard would never sign out.
- Give the same error for an unknown staff number and a wrong password.
- End all of an officer's sessions when their role changes or the account is disabled.

An idle timeout would also sign out an officer who is only watching for critical alerts. Ask prison operations whether a wall screen needs a separate, view-only mode.

## Prisoner devices

- The prisoner signs in with a prisoner number and PIN, with an officer present, or an officer unlocks the calling point.
- The server returns a session token and the approved contacts.
- The room token covers one call and one room, and is valid for 2 minutes to join.
- **Proposed:** each device also has its own credential, issued at enrolment, so a PIN is useless anywhere else.
- **Proposed:** hash PINs with Argon2id and lock after repeated failures. A PIN is short and easy to guess.

The system records who was signed in. It never claims that the voice belongs to that person.
