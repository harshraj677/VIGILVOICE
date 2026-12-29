"""Module 08: the secure deployment (deploy/secure) with a REAL Nginx, a REAL API process and,
for WSS signalling, a REAL LiveKit. The certificate authority is made for the test and thrown
away. Every connection checks the certificate. Nothing is opened beyond this machine.
"""

import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from conftest import ROOT, Database, query
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from test_call_page import PASSWORD, give_passwords
from test_livekit_integration import real  # noqa: F401
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from vigilvoice.config import Settings
from vigilvoice.livekit_service import room_token

IMAGE, SITE, LIVEKIT = "nginx:1.29-alpine", "vigilvoice.test", "livekit.vigilvoice.test"
SECURE = ROOT.parent / "deploy" / "secure"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def certificates(folder: Path) -> Path:
    """A throwaway authority and one certificate. Returns the authority's file."""
    now = datetime.now(UTC)

    def make(name: str, key: Any, issuer: Any, signer: Any, ca: bool) -> x509.Certificate:
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        built = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or subject)
                 .public_key(key.public_key()).serial_number(x509.random_serial_number())
                 .not_valid_before(now - timedelta(minutes=5)).not_valid_after(
                     now + timedelta(hours=1))
                 .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
                 .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                 .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                     signer.public_key()), False))
        if ca:
            built = built.add_extension(x509.KeyUsage(
                False, False, False, False, False, True, True, False, False), critical=True)
        else:
            built = built.add_extension(x509.SubjectAlternativeName(
                [x509.DNSName(SITE), x509.DNSName(LIVEKIT)]), critical=False)
        return built.sign(signer, hashes.SHA256())

    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = make("Throwaway test authority", ca_key, None, ca_key, True)
    own = make(SITE, key, ca.subject, ca_key, False)
    pem = serialization.Encoding.PEM
    (folder / "fullchain.pem").write_bytes(own.public_bytes(pem))
    (folder / "privkey.pem").write_bytes(key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (folder / "privkey.pem").chmod(0o644)  # the container's own user reads it; it is worthless
    authority = folder.parent / "authority.pem"
    authority.write_bytes(ca.public_bytes(pem))
    return authority


@dataclass
class Front:
    http: int
    https: int
    authority: Path
    container: str

    def tls(self) -> ssl.SSLContext:
        return ssl.create_default_context(cafile=str(self.authority))

    def client(self, name: str = SITE) -> httpx.Client:
        """As a browser that knows the name: connects here, checks the certificate for it."""
        class Here(httpx.HTTPTransport):
            def handle_request(self, request: httpx.Request) -> httpx.Response:
                return super().handle_request(httpx.Request(
                    request.method, request.url.copy_with(host="127.0.0.1"),
                    headers=request.headers, stream=request.stream,
                    extensions={**request.extensions, "sni_hostname": name}))

        return httpx.Client(transport=Here(verify=self.tls()), timeout=10,
                            base_url=f"https://{name}:{self.https}", headers={"host": name})

    def socket(self, path: str, name: str = SITE, **more: Any) -> Any:
        raw = socket.create_connection(("127.0.0.1", self.https), 5)
        return connect(f"wss://{name}{path}", sock=raw, ssl=self.tls(), server_hostname=name,
                       open_timeout=10, **more)


@pytest.fixture
def front(real: Settings, db: Database, tmp_path: Path) -> Iterator[Front]:  # noqa: F811
    if not shutil.which("docker") or subprocess.run(
            ["docker", "image", "inspect", IMAGE], capture_output=True).returncode:
        pytest.skip(f"needs Docker with {IMAGE}: docker pull {IMAGE}")
    query(db.owner, "DELETE FROM officer_credentials")
    give_passwords(db)
    certs, pages = tmp_path / "certs", tmp_path / "pages"
    certs.mkdir()
    pages.mkdir()
    (pages / "index.html").write_text("<title>dashboard</title>")
    (pages / ".secret").write_text("no")
    authority = certificates(certs)
    api, http, https = free_port(), free_port(), free_port()
    env = {**os.environ, "DATABASE_URL": db.api, "WORKER_DATABASE_URL": db.worker,
           "APP_ENV": "production", "DEV_AUTH": "false", "DASHBOARD_ORIGIN": f"https://{SITE}",
           "TRUSTED_PROXIES": "127.0.0.1", "LOGIN_ADDRESS_FAILURES": "5",
           "LIVEKIT_URL": real.livekit_url, "LIVEKIT_API_KEY": real.livekit_api_key,
           "LIVEKIT_API_SECRET": real.livekit_api_secret.get_secret_value(),
           "AUDIO_STORAGE_PATH": str(tmp_path / "audio"), "STATE_PATH": str(tmp_path / "state")}
    service = subprocess.Popen([sys.executable, "-m", "vigilvoice.serve", "--port", str(api)],
                               cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    project = f"vigilvoice-m08-{uuid4().hex[:8]}"
    compose = ["docker", "compose", "-p", project, "--env-file", "/dev/null", "-f",
               str(SECURE / "compose.yaml")]
    settings = {**os.environ, "SITE_NAME": SITE, "LIVEKIT_NAME": LIVEKIT, "CERTS": str(certs),
                "DASHBOARD": str(pages), "HTTP_PORT": str(http), "HTTPS_PORT": str(https),
                "API_UPSTREAM": f"host.docker.internal:{api}",
                "LIVEKIT_UPSTREAM": f"host.docker.internal:{(real.livekit_url).rsplit(':')[-1]}"}
    try:
        started = subprocess.run([*compose, "up", "-d"], env=settings, capture_output=True,
                                 text=True)
        assert started.returncode == 0, started.stderr
        found = Front(http, https, authority, f"{project}-proxy-1")
        end = time.monotonic() + 30
        while True:
            try:
                with found.client() as c:
                    if c.get("/v1/ready").status_code == 200:
                        break
            except (httpx.HTTPError, OSError):
                pass
            if time.monotonic() > end:
                raise AssertionError(subprocess.run(["docker", "logs", found.container],
                                                    capture_output=True, text=True).stderr)
            time.sleep(0.3)
        yield found
    finally:
        subprocess.run([*compose, "down", "-t", "1"], env=settings, capture_output=True)
        service.terminate()
        service.wait(15)


def sign_in(c: httpx.Client, password: str = PASSWORD, staff: str = "MON-A") -> httpx.Response:
    return c.post("/v1/auth/login", json={"staffNo": staff, "password": password},
                  headers={"origin": f"https://{SITE}"})


def test_the_secure_deployment(front: Front, real: Settings, db: Database) -> None:  # noqa: F811
    """One long test, as starting the parts takes most of the time."""
    # The certificate is checked, and a visitor without the authority is not let through.
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        httpx.get(f"https://127.0.0.1:{front.https}/")
    with pytest.raises(ssl.SSLCertVerificationError):  # right authority, wrong name
        front.tls().wrap_socket(socket.create_connection(("127.0.0.1", front.https)),
                                server_hostname="other.test")
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.load_verify_locations(front.authority)
    old.maximum_version = ssl.TLSVersion.TLSv1_1
    old.minimum_version = ssl.TLSVersion.TLSv1
    old.set_ciphers("ALL:@SECLEVEL=0")
    with pytest.raises((ssl.SSLError, ConnectionResetError)):
        old.wrap_socket(socket.create_connection(("127.0.0.1", front.https)), server_hostname=SITE)

    # HTTP only sends the visitor on, and never to a name that the visitor chose.
    moved = httpx.get(f"http://127.0.0.1:{front.http}/live?q=x", headers={"host": "evil.test"})
    assert (moved.status_code, moved.headers["location"]) == (301, f"https://{SITE}/live?q=x")

    with front.client() as c:
        page = c.get("/")
        for name, value in (("strict-transport-security", "max-age=300"),
                            ("x-frame-options", "DENY"), ("x-content-type-options", "nosniff"),
                            ("cross-origin-opener-policy", "same-origin")):
            assert page.headers[name] == value, name
        policy = page.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in policy and f"wss://{LIVEKIT}" in policy
        assert "nginx/" not in page.headers.get("server", "")
        assert c.get("/v1/ready").headers["strict-transport-security"] == "max-age=300"
        for hidden in ("/openapi.json", "/docs", "/redoc", "/.secret", "/v1/../.env",
                       "/%2e%2e/etc/passwd"):
            assert c.get(hidden).status_code in (400, 404), hidden

        # Who the visitor is. The development header does nothing, and origins are checked.
        assert c.get("/v1/auth/me", headers={"x-dev-officer": "ADM-A"}).status_code == 401
        assert c.post("/v1/auth/login", json={"staffNo": "MON-A", "password": PASSWORD},
                      headers={"origin": "https://evil.test"}).status_code == 403
        cookie = sign_in(c).headers["set-cookie"]
        assert all(w in cookie for w in ("HttpOnly", "Secure", "SameSite=strict")) \
            or "samesite=strict" in cookie.lower()
        assert c.get("/v1/auth/me").json()["staffNo"] == "MON-A"
        cors = c.options("/v1/auth/login", headers={"origin": "https://evil.test",
                                                     "access-control-request-method": "POST"})
        assert "access-control-allow-origin" not in cors.headers

        # A body that is too large stops at the proxy.
        assert c.post("/v1/incidents", content=b"x" * 100_000).status_code == 413

        # The live feed over WSS, and its end after signing out.
        session = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
        ticket = c.post("/v1/live/ws-tickets", headers={"origin": f"https://{SITE}"}
                        ).json()["ticket"]
        with front.socket("/v1/live/events", origin=f"https://{SITE}",
                          additional_headers={"cookie": session}) as feed:
            feed.send(json.dumps({"type": "auth", "ticket": ticket}))
            assert json.loads(feed.recv(10))["type"] == "hello"
            assert c.post("/v1/auth/logout", headers={"origin": f"https://{SITE}"}
                          ).status_code == 204
            with pytest.raises(ConnectionClosed) as closed:
                end = time.monotonic() + 15
                while time.monotonic() < end:
                    feed.recv(15)
            assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008
        with pytest.raises((InvalidStatus, ConnectionClosed)):
            with front.socket("/v1/live/events", origin="https://evil.test") as stranger:
                stranger.send(json.dumps({"type": "auth", "ticket": "x"}))
                stranger.recv(5)

    # LiveKit's signalling over WSS: with a room token, and its administration is closed.
    token = room_token(real, "m08-https", "inmate", publish=True)
    with front.client(LIVEKIT) as media:
        assert media.get("/rtc/validate").status_code == 401
        assert media.get("/rtc/validate", params={"access_token": token}).status_code != 401
        assert media.post("/twirp/livekit.RoomService/ListRooms", json={}).status_code == 404

    # Guessing. The service sees the visitor's address and not the proxy's.
    with front.client() as c:
        answers = [sign_in(c, "wrong password here", f"NOBODY-{i}") for i in range(25)]
        codes = [a.status_code for a in answers]
        assert codes[0] == 401 and codes[-1] == 429
        assert set(codes) == {401, 429}
        c.get("/v1/dashboard/search", params={"q": "private-words"})
    logs = subprocess.run(["docker", "logs", front.container], capture_output=True, text=True)
    assert "/v1/dashboard/search" in logs.stdout
    assert "private-words" not in logs.stdout + logs.stderr and token not in logs.stdout
