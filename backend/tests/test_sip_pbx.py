"""The test telephone exchange (deploy/asterisk) with a REAL Asterisk in Docker.

Two small SIP phones in this file sign in, call and exchange sound through the published
ports, as a softphone does. The exchange has its own ports and passwords and is removed
afterwards; one that is already running is not touched. Nothing leaves this machine.
"""

import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import pytest

PBX = Path(__file__).parents[2] / "deploy" / "asterisk"
IMAGE, HOST = "vigilvoice-asterisk:22.9", "127.0.0.1"
SOUND = bytes(range(160))  # 20 ms of G.711


@dataclass
class Message:
    first: str
    headers: dict[str, str]
    vias: list[str]
    body: str

    @classmethod
    def read(cls, raw: bytes) -> "Message":
        head, _, body = raw.decode("utf-8", "replace").partition("\r\n\r\n")
        first, *lines = head.split("\r\n")
        pairs = [(n.strip().lower(), v.strip()) for n, _, v in (x.partition(":") for x in lines)]
        return cls(first, dict(pairs), [v for n, v in pairs if n == "via"], body)

    @property
    def status(self) -> int:
        return int(self.first.split()[1]) if self.first.startswith("SIP/2.0") else 0

    @property
    def method(self) -> str:
        return self.headers["cseq"].split()[1]


def udp() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((HOST, 0))
    s.settimeout(5)
    return s


@dataclass
class Phone:
    number: str
    password: str
    port: int
    sip: socket.socket = field(default_factory=udp)
    rtp: socket.socket = field(default_factory=udp)
    count: int = 0

    @property
    def me(self) -> str:
        return f"<sip:{self.number}@{HOST}:{self.sip.getsockname()[1]}>"

    def sdp(self) -> str:
        return (f"v=0\r\no=- 1 1 IN IP4 {HOST}\r\ns=-\r\nc=IN IP4 {HOST}\r\nt=0 0\r\n"
                f"m=audio {self.rtp.getsockname()[1]} RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\n")

    def send(self, first: str, headers: dict[str, str], body: str = "",
             vias: list[str] | None = None) -> None:
        kind = {"Content-Type": "application/sdp"} if body else {}
        lines = [first, *(f"Via: {v}" for v in vias or []),
                 *(f"{n}: {v}" for n, v in {**headers, **kind}.items()),
                 f"Content-Length: {len(body)}", "", body]
        self.sip.sendto("\r\n".join(lines).encode(), (HOST, self.port))

    def next(self) -> Message:
        """The next message. The exchange's checks that the phone is there are answered."""
        end = time.monotonic() + 10
        while time.monotonic() < end:
            message = Message.read(self.sip.recv(65535))
            if message.first.startswith("OPTIONS"):
                self.reply(message, "200 OK")
            else:
                return message
        raise TimeoutError

    def until(self, method: str) -> Message:
        while not (message := self.next()).first.startswith(method):
            pass
        return message

    def reply(self, to: Message, status: str, body: str = "") -> None:
        tag = "" if "tag=" in to.headers["to"] else f";tag={self.number}"
        self.send(f"SIP/2.0 {status}", {
            "From": to.headers["from"], "To": to.headers["to"] + tag, "Contact": self.me,
            "Call-ID": to.headers["call-id"], "CSeq": to.headers["cseq"]}, body, to.vias)

    def ask(self, method: str, uri: str, headers: dict[str, str], body: str = "") -> Message:
        """Sends a request, signs it when the exchange asks, and gives the final answer."""
        extra: dict[str, str] = {}
        while True:
            self.count += 1
            via = f"SIP/2.0/UDP {HOST}:{self.sip.getsockname()[1]};rport;branch=z9hG4bK{uuid4().hex}"
            sent = {**headers, "CSeq": f"{self.count} {method}", "Max-Forwards": "70",
                    "Contact": self.me}
            self.send(f"{method} {uri} SIP/2.0", {**sent, **extra}, body, [via])
            while (answer := self.next()).status < 200 or answer.method != method:
                pass
            if method == "INVITE":
                target = uri
                if answer.status == 200:
                    target = answer.headers["contact"].strip("<>")
                    via += "ack"
                self.send(f"ACK {target} SIP/2.0", {**sent, "To": answer.headers["to"],
                          "CSeq": f"{self.count} ACK"}, "", [via])
            if answer.status != 401 or extra or not self.password:
                return answer
            extra = {"Authorization": self.sign(method, uri, answer.headers["www-authenticate"])}

    def sign(self, method: str, uri: str, challenge: str) -> str:
        def md5(*parts: str) -> str:
            return hashlib.md5(":".join(parts).encode()).hexdigest()

        realm, nonce = (re.findall(rf'\b{n}="([^"]*)"', challenge)[0] for n in ("realm", "nonce"))
        opaque = re.findall(r'opaque="([^"]*)"', challenge)
        answer = md5(md5(self.number, realm, self.password), nonce, "00000001", "abc", "auth",
                     md5(method, uri))
        return (f'Digest username="{self.number}", realm="{realm}", nonce="{nonce}", uri="{uri}", '
                f'response="{answer}", algorithm=MD5, qop=auth, nc=00000001, cnonce="abc"'
                + "".join(f', opaque="{o}"' for o in opaque))

    def register(self, seconds: int = 120) -> int:
        address = f"<sip:{self.number}@{HOST}>"
        return self.ask("REGISTER", f"sip:{HOST}:{self.port}", {
            "From": f"{address};tag=r", "To": address, "Call-ID": uuid4().hex,
            "Expires": str(seconds)}).status

    def call(self, number: str) -> Message:
        return self.ask("INVITE", f"sip:{number}@{HOST}:{self.port}", {
            "From": f"<sip:{self.number}@{HOST}>;tag=c", "To": f"<sip:{number}@{HOST}>",
            "Call-ID": uuid4().hex}, self.sdp())

    def hang_up(self, answer: Message) -> int:
        return self.ask("BYE", answer.headers["contact"].strip("<>"), {
            n: answer.headers[n.lower()] for n in ("From", "To", "Call-ID")}).status

    def speak(self, sdp: str, sound: bytes = SOUND) -> None:
        port = int(re.findall(r"m=audio (\d+)", sdp)[0])
        assert f"c=IN IP4 {HOST}" in sdp, "the phone was sent to an address it cannot reach"
        for i in range(10):
            head = (0x80000000 + i).to_bytes(4, "big") + (i * 160).to_bytes(4, "big") + b"test"
            self.rtp.sendto(head + sound, (HOST, port))
            time.sleep(0.02)

    def hears(self, sound: bytes = SOUND) -> bool:
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if self.rtp.recv(2048)[12:] == sound:
                return True
        return False


@dataclass
class Exchange:
    port: int
    env: dict[str, str]
    container: str
    events: Path

    def phone(self, number: str, password: str | None = None) -> Phone:
        known = self.env.get(f"SIP_PASSWORD_{number}", "") if password is None else password
        return Phone(number, known, self.port)

    def saw(self, pattern: str) -> bool:
        """Did events.py print this? Lines may take a moment."""
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if re.search(pattern, self.events.read_text("utf-8")):
                return True
            time.sleep(0.1)
        return False

    def cli(self, command: str) -> str:
        return subprocess.run(["docker", "exec", self.container, "asterisk", "-rx", command],
                              capture_output=True, text=True, timeout=20).stdout


def free_ports(many: int, kinds: tuple[socket.SocketKind, ...]) -> int:
    """The first of `many` ports in a row that nobody uses."""
    for start in range(20000 + secrets.randbelow(200) * 100, 48000, 100):
        held: list[socket.socket] = []
        try:
            for port in range(start, start + many):
                for kind in kinds:
                    held.append(socket.socket(socket.AF_INET, kind))
                    held[-1].bind((HOST, port))
            return start
        except OSError:
            continue
        finally:
            for s in held:
                s.close()
    raise RuntimeError("no free ports")


def run_exchange(folder: Path, **more: str) -> Iterator[Exchange]:
    if not shutil.which("docker") or subprocess.run(
            ["docker", "image", "inspect", IMAGE], capture_output=True).returncode:
        pytest.skip(f"needs Docker with {IMAGE}: see deploy/asterisk/README.md")
    sip = free_ports(2, (socket.SOCK_DGRAM, socket.SOCK_STREAM))
    rtp = free_ports(10, (socket.SOCK_DGRAM,))
    env = {**os.environ, "PBX_ADDRESS": HOST, "SIP_PORT": str(sip), "AMI_PORT": str(sip + 1),
           "RTP_START": str(rtp), "RTP_END": str(rtp + 9),
           **more, **{n: secrets.token_hex(12)
              for n in ("SIP_PASSWORD_1001", "SIP_PASSWORD_1002", "AMI_PASSWORD")}}
    project = f"vigilvoice-pbx-test-{uuid4().hex[:8]}"
    compose = ["docker", "compose", "-p", project, "--env-file", os.devnull,
               "-f", str(PBX / "compose.yaml")]
    printed = folder / "events.txt"
    watcher = None
    try:
        # --build: the configuration is inside the image, so test the files as they are now.
        up = subprocess.run([*compose, "up", "-d", "--build", "--wait"], env=env,
                            capture_output=True, text=True, timeout=120)
        assert up.returncode == 0, up.stderr
        with printed.open("w") as out:
            watcher = subprocess.Popen([sys.executable, str(PBX / "events.py")], env=env,
                                       stdout=out, stderr=subprocess.STDOUT)
        found = Exchange(sip, env, f"{project}-asterisk-1", printed)
        assert found.saw("Watching")
        yield found
    finally:
        if watcher:
            watcher.kill()
            watcher.wait()
        subprocess.run([*compose, "down", "-v", "-t", "3"], env=env, capture_output=True)


@pytest.fixture(scope="module")
def pbx(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Exchange]:
    audio = free_ports(1, (socket.SOCK_STREAM,))
    yield from run_exchange(tmp_path_factory.mktemp("pbx"), AUDIO_PORT=str(audio))


def test_a_phone_signs_in_and_out(pbx: Exchange) -> None:
    phone = pbx.phone("1001")
    assert phone.register() == 200
    assert "sip:1001@" in pbx.cli("pjsip show contacts")
    assert pbx.saw("SuccessfulAuth .*AccountID=1001")
    assert pbx.saw("ContactStatus .*AOR=1001 ")
    assert phone.register(0) == 200
    assert "sip:1001@" not in pbx.cli("pjsip show contacts")
    assert pbx.saw("ContactStatus .*AOR=1001 .*Removed")


def test_a_wrong_password_or_name_is_refused(pbx: Exchange) -> None:
    assert pbx.phone("1002", "wrong").register() == 401
    assert pbx.saw("ChallengeResponseFailed .*AccountID=1002")
    assert pbx.phone("9999", "wrong").register() == 401
    assert "sip:" not in pbx.cli("pjsip show contacts").replace("sip:1001@", "")


def test_a_call_between_two_phones(pbx: Exchange) -> None:
    caller, other = pbx.phone("1001"), pbx.phone("1002")
    assert caller.register() == other.register() == 200
    # The caller waits for an answer, so the other phone picks up in between.
    with ThreadPoolExecutor(1) as pool:
        calling = pool.submit(caller.call, "1002")
        invite = other.until("INVITE")
        assert "1001" in invite.headers["from"]
        other.reply(invite, "180 Ringing")
        other.reply(invite, "200 OK", other.sdp())
        answer = calling.result(15)
    assert answer.status == 200
    other.until("ACK")
    there, back = SOUND, SOUND[::-1]
    # Both send from the start, as real phones do. Asterisk needs it here: 127.0.0.1 in a
    # phone's offer means the container itself, until the phone's own sound shows the way back.
    other.speak(invite.body, back)
    caller.speak(answer.body, there)
    assert other.hears(there)
    other.speak(invite.body, back)
    assert caller.hears(back)
    assert caller.hang_up(answer) == 200
    other.reply(other.until("BYE"), "200 OK")
    for event in ("DialBegin .*PJSIP/1001.*PJSIP/1002", "ChannelStateDesc=Ringing",
                  "DialEnd .*PJSIP/1002.*DialStatus=ANSWER", "BridgeEnter .*BridgeNumChannels=2",
                  "Hangup .*PJSIP/1002.*Normal Clearing"):
        assert pbx.saw(event), event


def test_the_exchange_rings_a_phone(pbx: Exchange) -> None:
    """One phone is enough to test receiving a call: it hears itself (600 is the echo)."""
    phone = pbx.phone("1001")
    assert phone.register() == 200
    pbx.cli("channel originate PJSIP/1001 extension 600@internal")
    invite = phone.until("INVITE")
    phone.reply(invite, "200 OK", phone.sdp())
    phone.until("ACK")
    phone.speak(invite.body)
    assert phone.hears()
    pbx.cli("channel request hangup all")
    phone.reply(phone.until("BYE"), "200 OK")


def test_the_echo_number(pbx: Exchange) -> None:
    phone = pbx.phone("1001")
    answer = phone.call("600")
    assert answer.status == 200
    phone.speak(answer.body)
    assert phone.hears()
    assert phone.hang_up(answer) == 200


def test_calls_that_must_fail(pbx: Exchange) -> None:
    assert pbx.phone("1001", "").call("600").status == 401
    assert pbx.phone("1001", "wrong").call("600").status == 401
    known = pbx.phone("1001")
    assert known.call("919876543210").status == 404  # there is no way to an outside number
    gone = pbx.phone("1002")
    assert gone.register() == gone.register(0) == 200
    assert known.call("1002").status >= 400


def test_a_message_cut_on_the_way_does_not_end_the_call(pbx: Exchange) -> None:
    """Asterisk drops the call if the rest of a message is 5 ms late: relay.py prevents it."""
    sent = threading.Event()

    def bridge(server: socket.socket) -> None:
        with server.accept()[0] as line:
            try:
                for _ in range(50):
                    line.sendall(bytes((0x10, 320 >> 8, 320 & 0xFF)))
                    time.sleep(0.03)
                    line.sendall(bytes(320))
                sent.set()
                while line.recv(4096):
                    pass
            except OSError:
                pass

    with socket.create_server((HOST, int(pbx.env["AUDIO_PORT"]))) as server:
        threading.Thread(target=bridge, args=(server,), daemon=True).start()
        phone = pbx.phone("1001")
        assert phone.register() == 200
        answer = phone.call("700")
        assert answer.status == 200
        assert sent.wait(10), "the exchange dropped the call"
        assert phone.hang_up(answer) == 200  # 481 if the exchange had ended it


def test_the_event_account_only_watches(pbx: Exchange) -> None:
    with socket.create_connection((HOST, int(pbx.env["AMI_PORT"])), 5) as ami:
        ami.sendall(f"Action: Login\r\nUsername: events\r\nSecret: {pbx.env['AMI_PASSWORD']}\r\n"
                    "Events: off\r\n\r\nAction: Originate\r\nChannel: PJSIP/1001\r\n"
                    "Context: internal\r\nExten: 600\r\nPriority: 1\r\n\r\n"
                    "Action: Logoff\r\n\r\n".encode())
        said = b"".join(iter(lambda: ami.recv(4096), b"")).decode()
    assert "Authentication accepted" in said and "Permission denied" in said


def test_a_weak_password_stops_the_start(pbx: Exchange) -> None:
    for weak in ("CHANGE_ME", "short", "a-long-value;with-a-comment"):
        run = subprocess.run(["docker", "run", "--rm", "-e", f"SIP_PASSWORD_1001={weak}",
                              "-e", "SIP_PASSWORD_1002=x", "-e", "AMI_PASSWORD=x", IMAGE],
                             capture_output=True, text=True, timeout=30)
        assert run.returncode == 1 and "SIP_PASSWORD_1001" in run.stderr
        assert weak not in run.stderr
