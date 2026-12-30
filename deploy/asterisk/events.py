"""Prints the test exchange's events as they happen: phones signing in, and calls.

    python deploy/asterisk/events.py          (Ctrl+C stops it)

It reads AMI_PASSWORD from deploy/asterisk/.env. It can only watch, not place or end a call.
"""

import os
import socket
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

# Asterisk's name for each event, and the fields worth showing.
SHOWN = {
    "ContactStatus": ("AOR", "ContactStatus"),
    "SuccessfulAuth": ("AccountID",),
    "ChallengeResponseFailed": ("AccountID",),
    "InvalidAccountID": ("AccountID",),
    "Newchannel": ("Channel", "CallerIDNum", "Exten"),
    "DialBegin": ("Channel", "DestChannel"),
    "Newstate": ("Channel", "ChannelStateDesc"),
    "DialEnd": ("DestChannel", "DialStatus"),
    "BridgeEnter": ("Channel", "BridgeNumChannels"),
    "BridgeLeave": ("Channel", "BridgeNumChannels"),
    "Hangup": ("Channel", "Cause-txt"),
}


def settings() -> dict[str, str]:
    found: dict[str, str] = {}
    file = Path(__file__).with_name(".env")
    if file.exists():
        for line in file.read_text("utf-8").splitlines():
            name, sign, value = line.partition("=")
            if sign and not name.lstrip().startswith("#"):
                found[name.strip()] = value.strip()
    return {**found, **os.environ}


def messages(connection: socket.socket) -> Iterator[dict[str, str]]:
    with connection.makefile("r", encoding="utf-8", errors="replace", newline="\r\n") as lines:
        lines.readline()  # Asterisk's greeting
        message: dict[str, str] = {}
        for line in lines:
            name, sign, value = line.rstrip("\r\n").partition(": ")
            if sign:
                message[name] = value
            elif message:
                yield message
                message = {}


def main() -> None:
    values = settings()
    password = values.get("AMI_PASSWORD")
    if not password:
        sys.exit("AMI_PASSWORD is not set in deploy/asterisk/.env")
    address = ("127.0.0.1", int(values.get("AMI_PORT", "5038")))
    try:
        connection = socket.create_connection(address, 5)
    except OSError:
        sys.exit("The exchange does not answer. Is its container running?")
    with connection:
        connection.settimeout(None)
        connection.sendall(
            f"Action: Login\r\nUsername: events\r\nSecret: {password}\r\n\r\n".encode())
        for message in messages(connection):
            if message.get("Response") == "Error":
                sys.exit(f"The exchange refused: {message.get('Message')}")
            if message.get("Response") == "Success":
                print("Watching.", flush=True)
            event = message.get("Event", "")
            if event in SHOWN:
                about = "  ".join(f"{name}={message.get(name, '')}" for name in SHOWN[event])
                print(f"{datetime.now():%H:%M:%S}  {event:<24}{about}", flush=True)
    sys.exit("The exchange closed the connection.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
