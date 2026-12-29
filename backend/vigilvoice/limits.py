"""How often one network address may fail to sign in.

The account lock (auth_api.py) stops guessing one officer's password. This stops one
address from trying many officers, or from locking every account on purpose. It counts in
memory, so each API process counts for itself, and a restart forgets. The proxy limits
requests as well: deploy/secure/nginx.conf.
"""

import time
from collections import deque
from collections.abc import Callable
from ipaddress import IPv6Address, ip_address, ip_network

from starlette.requests import HTTPConnection

MAX_KEYS = 10_000  # so that many addresses cannot fill the memory


def client_address(request: HTTPConnection, trusted_proxies: str) -> str:
    """X-Real-IP is believed only from a proxy named in TRUSTED_PROXIES. Anyone else could
    write what they like in it. An IPv6 network counts as one address."""
    host = request.client.host if request.client else "unknown"
    if host in {p.strip() for p in trusted_proxies.split(",") if p.strip()}:
        host = request.headers.get("x-real-ip", "").strip() or host
    try:
        address = ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ip_network((address, 64), strict=False))
    return str(address)


class Failures:
    """At most `limit` for each key in any `window_s` seconds."""

    def __init__(self, limit: int, window_s: float,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self._seen: dict[str, deque[float]] = {}

    def take(self, key: str) -> float:
        """Count one attempt now, before it is checked, so that many at once cannot pass.
        Returns 0, or for how many seconds the key must wait; then nothing is counted."""
        now = self.clock()
        seen = self._seen.setdefault(key, deque())
        while seen and seen[0] <= now - self.window_s:
            seen.popleft()
        if len(seen) >= self.limit:
            return max(seen[0] + self.window_s - now, 1.0)
        seen.append(now)
        if len(self._seen) > MAX_KEYS:
            self._forget(now)
        return 0.0

    def give_back(self, key: str) -> None:
        """The attempt was right, so it was not a failure."""
        if seen := self._seen.get(key):
            seen.pop()

    def _forget(self, now: float) -> None:
        for key in [k for k, s in self._seen.items() if not s or s[-1] <= now - self.window_s]:
            del self._seen[key]
        while len(self._seen) > MAX_KEYS:  # all are recent: the oldest entry goes
            del self._seen[next(iter(self._seen))]
