"""Start the API: python -m vigilvoice.serve

Binds to this machine by default. Proxy headers are never trusted here.
"""

import argparse
import sys

import uvicorn

from .check import api_problems
from .config import Settings

LOOPBACK = ("127.0.0.1", "::1", "localhost")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    cfg = Settings()
    if problems := api_problems(cfg):
        sys.exit("\n".join(problems))
    if cfg.dev_auth and args.host not in LOOPBACK:
        parser.error("With DEV_AUTH on, the server may only bind to this machine.")
    uvicorn.run("vigilvoice.api:app", host=args.host, port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
