"""Module 08: the built dashboard in a REAL browser, with the script policy of each page.

Needs dashboard/out (npm run build) and Chrome. Plain HTTP on this machine: the certificate
part is in test_m08_https.py. All data is invented.
"""

import asyncio
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from browser import Browser, installed
from conftest import ROOT, Database, query
from test_browser_call import beeps
from test_call_page import PASSWORD, give_passwords
from test_m08_https import free_port

from vigilvoice.config import Settings

DASHBOARD = ROOT.parent / "dashboard"
PAGES = {"ADM-A": ["/", "/admin"], "SUP-A": ["/", "/live", "/recordings", "/alerts", "/incidents",
                                             "/transcripts", "/reports", "/admin"]}


@pytest.mark.parametrize("staff", PAGES)
def test_the_pages_work_and_a_foreign_script_does_not(cfg: Settings, db: Database, tmp_path: Path,
                                                      staff: str) -> None:
    if not (DASHBOARD / "out" / "index.html").exists() or not installed() \
            or not shutil.which("node"):
        pytest.skip("needs Chrome, Node and a built dashboard")
    query(db.owner, "DELETE FROM officer_credentials")
    give_passwords(db)
    api, port = free_port(), free_port()
    site = f"http://localhost:{port}"
    env = {**os.environ, "DATABASE_URL": db.api, "WORKER_DATABASE_URL": db.worker,
           "APP_ENV": "development", "DEV_AUTH": "false", "DASHBOARD_ORIGIN": site,
           "AUDIO_STORAGE_PATH": str(cfg.audio_storage_path), "STATE_PATH": str(cfg.state_path)}
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    running = [subprocess.Popen([sys.executable, "-m", "vigilvoice.serve", "--port", str(api)],
                                cwd=ROOT, env=env, **quiet),  # type: ignore[call-overload]
               subprocess.Popen(["node", "scripts/serve.mjs"], cwd=DASHBOARD, **quiet,  # type: ignore[call-overload]
                                env={**os.environ, "PORT": str(port),
                                     "VIGILVOICE_API": f"http://127.0.0.1:{api}"})]

    async def visit() -> None:
        async with Browser(installed()[0], tmp_path / "profile",
                           beeps(tmp_path / "one.wav", 500)) as browser:
            tab = await browser.tab()
            await tab.open(f"{site}/login")
            await tab.until("h1", "")
            await asyncio.sleep(1)
            await tab.type("#staff", staff)
            await tab.type("input[type=password]", PASSWORD)
            await tab.click("button[type=submit]")
            await tab.until("main#content h1", "")
            for page in PAGES[staff]:
                await tab.open(site + page)
                await tab.until("main#content h1", "")
                await asyncio.sleep(0.7)  # what the page asks for has come
            shown = await tab.until("main#content", "Security controls")
            assert "Recordings are stored without encryption" in shown
            assert "It is not a security approval" in shown and "Sign-in ends" in shown
            refused = [p for p in tab.problems if "Content Security Policy" in p]
            assert refused == [], refused
            # What an attacker who can write into a page would try.
            await tab.js("""(() => { const s = document.createElement("script");
                s.textContent = "window.stolen = 1"; document.body.append(s); })()""")
            assert await tab.js("window.stolen === undefined") is True
            await tab.until("body", "")
            assert any("Content Security Policy" in p for p in tab.problems)

    try:
        end = time.monotonic() + 30
        while True:
            try:
                if httpx.get(f"{site}/v1/ready").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            assert time.monotonic() < end, "the service did not start"
            time.sleep(0.2)
        asyncio.run(visit())
    finally:
        for process in running:
            process.terminate()
            process.wait(15)
